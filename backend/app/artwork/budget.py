"""Muse image quota accounting; uncertain charges always count against caps."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.budget import _advisory_lock_key, day_scope_key
from app.core.settings import Settings
from app.models import ArtworkTask, ProviderQuotaReservation, WorkflowRun


class QuotaExceeded(ValueError):
    pass


def reserve_image(
    session: Session, settings: Settings, task: ArtworkTask, run_id: UUID
) -> ProviderQuotaReservation:
    scope = day_scope_key(settings)
    session.execute(select(func.pg_advisory_xact_lock(_advisory_lock_key("muse:" + scope))))
    run = session.get(WorkflowRun, run_id)
    if run is None or not isinstance(run.params, dict):
        raise QuotaExceeded("BLOCKED_BUDGET")
    cap = int(run.params.get("max_muse_submissions", 0))
    reservations = list(
        session.scalars(
            select(ProviderQuotaReservation)
            .where(ProviderQuotaReservation.provider == "muse")
            .with_for_update()
        )
    )
    existing = next((r for r in reservations if r.artwork_task_id == task.id), None)
    if existing is not None and existing.status == "reserved":
        return existing
    counted = [r for r in reservations if r.status != "released"]
    # Historical retries remain counted even across days: conservative until a
    # per-attempt ledger is added to the frozen foundation schema.
    day_used = sum(r.units for r in counted if r.scope_key == scope)
    run_used = sum(r.units for r in counted if r.workflow_run_id == run_id)
    is_offline_mock = (
        run.params.get("profile") == "offline"
        and str(run.provider_profile) == "mock"
        and str(run.mode) == "fixture"
    )
    day_cap = None if is_offline_mock else settings.muse_max_submissions_per_day
    if not settings.ai_budget_unlimited and (
        cap <= 0
        or run_used + 1 > cap
        or (day_cap is not None and (day_cap <= 0 or day_used + 1 > day_cap))
    ):
        raise QuotaExceeded("BLOCKED_BUDGET")
    previous = existing.units if existing and existing.status != "released" else 0
    task.usage = {
        **task.usage,
        "quota_previous_units": previous,
        "quota_previous_status": existing.status if existing else "released",
    }
    if existing:
        # Keep the original day so retries cannot erase past charges. If the day
        # changes, reserve conservatively against both the historical/current cap.
        if existing.scope_key != scope and previous and not settings.ai_budget_unlimited:
            if day_used + previous + 1 > settings.muse_max_submissions_per_day:
                raise QuotaExceeded("BLOCKED_BUDGET")
        existing.scope_key = scope
        existing.units = previous + 1
        existing.status = "reserved"
        row = existing
    else:
        row = ProviderQuotaReservation(
            scope_key=scope,
            provider="muse",
            workflow_run_id=run_id,
            artwork_task_id=task.id,
            units=1,
            status="reserved",
        )
        session.add(row)
    session.flush()
    return row


def settle_image(session: Session, task: ArtworkTask, status: str) -> None:
    row = session.scalar(
        select(ProviderQuotaReservation)
        .where(ProviderQuotaReservation.artwork_task_id == task.id)
        .with_for_update()
    )
    if row is None:
        return
    if status not in {"released", "consumed", "uncertain"}:
        raise ValueError("invalid quota status")
    if status == "released" and int(task.usage.get("quota_previous_units", 0)):
        row.units = int(task.usage["quota_previous_units"])
        row.status = str(task.usage["quota_previous_status"])
    else:
        row.status = (
            "uncertain"
            if status == "consumed" and task.usage.get("quota_previous_status") == "uncertain"
            else status
        )
