"""Atomic AI budget reservation, release, and reconciliation."""

import hashlib
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError
from app.core.settings import Settings
from app.models import AIBudgetReservation, WorkflowRun, utcnow
from app.schemas.ai import ProviderUsage
from app.schemas.enums import CostStatus, ProviderProfile, ReservationStatus

MTOK = Decimal(1_000_000)


def day_scope_key(settings: Settings, now: datetime | None = None) -> str:
    instant = (now or utcnow()).astimezone(UTC)
    tz = ZoneInfo(settings.app_timezone)
    local_date = instant.astimezone(tz).date().isoformat()
    return f"day:{local_date}"


def estimate_gemini_cost(settings: Settings, profile: ProviderProfile) -> Decimal:
    if profile == ProviderProfile.MOCK:
        return Decimal(0)
    if settings.ai_gemini_max_cost_per_call_usd is None:
        if settings.ai_budget_unlimited:
            return Decimal(0)
        raise AIProviderError("disabled", diagnostics=["price_cap_missing"])
    return settings.ai_gemini_max_cost_per_call_usd


def compute_gemini_cost(
    settings: Settings,
    usage: ProviderUsage,
    profile: ProviderProfile,
) -> tuple[Decimal | None, CostStatus]:
    if profile == ProviderProfile.MOCK:
        return Decimal(0), CostStatus.ACTUAL
    if (
        settings.ai_gemini_price_input_per_mtok_usd is not None
        and settings.ai_gemini_price_output_per_mtok_usd is not None
        and usage.input_tokens is not None
        and usage.output_tokens is not None
    ):
        in_cost = (Decimal(usage.input_tokens) / MTOK) * settings.ai_gemini_price_input_per_mtok_usd
        out_cost = (
            Decimal(usage.output_tokens) / MTOK
        ) * settings.ai_gemini_price_output_per_mtok_usd
        return (in_cost + out_cost).quantize(Decimal("0.000001")), CostStatus.ESTIMATED
    return None, CostStatus.UNKNOWN


def _reserved_total(rows: list[AIBudgetReservation]) -> Decimal:
    total = Decimal(0)
    for row in rows:
        if row.status in {ReservationStatus.RESERVED, ReservationStatus.UNCERTAIN}:
            total += row.amount_usd
        elif row.status == ReservationStatus.CONSUMED:
            total += row.actual_usd if row.actual_usd is not None else row.amount_usd
    return total


def _advisory_lock_key(scope_key: str) -> int:
    # Deterministic signed 64-bit integer from sha256(scope_key) for pg_advisory_xact_lock.
    return int.from_bytes(
        hashlib.sha256(scope_key.encode("utf-8")).digest()[:8], "big", signed=True
    )


def reserve_budget(
    session: Session,
    *,
    settings: Settings,
    profile: ProviderProfile,
    amount_usd: Decimal,
    workflow_run_id: UUID | None = None,
    stage_job_id: UUID | None = None,
    run_budget_usd: Decimal | None = None,
    now: datetime | None = None,
) -> AIBudgetReservation:
    """Atomically check day and run caps and reserve estimated max cost."""
    instant = now or utcnow()
    scope = day_scope_key(settings, instant)

    if profile == ProviderProfile.MOCK:
        amount_usd = Decimal(0)

    if stage_job_id is not None:
        existing = session.scalars(
            select(AIBudgetReservation)
            .where(AIBudgetReservation.stage_job_id == stage_job_id)
            .with_for_update()
        ).one_or_none()
        if existing is not None:
            if existing.status == ReservationStatus.RESERVED:
                return existing
            if existing.status == ReservationStatus.UNCERTAIN and not settings.ai_budget_unlimited:
                raise AIProviderError("budget_exceeded", diagnostics=["uncertain_reservation"])

    # Serialize concurrent reservations for the same day scope and run.
    session.execute(select(func.pg_advisory_xact_lock(_advisory_lock_key(scope))))
    if workflow_run_id is not None:
        run_row = session.scalars(
            select(WorkflowRun).where(WorkflowRun.id == workflow_run_id).with_for_update()
        ).one_or_none()
        if run_budget_usd is None and run_row is not None:
            run_budget_usd = run_row.budget_usd

    if amount_usd > 0 and not settings.ai_budget_unlimited:
        day_rows = list(
            session.scalars(
                select(AIBudgetReservation)
                .where(AIBudgetReservation.scope_key == scope)
                .with_for_update()
            )
        )
        day_spent = _reserved_total(day_rows)
        if day_spent + amount_usd > settings.ai_daily_budget_usd:
            raise AIProviderError("budget_exceeded", diagnostics=["daily_budget_exceeded"])

        if workflow_run_id is not None:
            cap = run_budget_usd if run_budget_usd is not None else settings.ai_run_budget_usd
            run_rows = list(
                session.scalars(
                    select(AIBudgetReservation)
                    .where(AIBudgetReservation.workflow_run_id == workflow_run_id)
                    .with_for_update()
                )
            )
            run_spent = _reserved_total(run_rows)
            if run_spent + amount_usd > cap:
                raise AIProviderError("budget_exceeded", diagnostics=["run_budget_exceeded"])

    if stage_job_id is not None:
        existing_released = session.scalars(
            select(AIBudgetReservation)
            .where(AIBudgetReservation.stage_job_id == stage_job_id)
            .with_for_update()
        ).one_or_none()
        if existing_released is not None:
            existing_released.scope_key = scope
            existing_released.amount_usd = amount_usd
            existing_released.actual_usd = None
            existing_released.status = ReservationStatus.RESERVED
            existing_released.updated_at = instant
            session.flush()
            return existing_released

    reservation = AIBudgetReservation(
        scope_key=scope,
        workflow_run_id=workflow_run_id,
        stage_job_id=stage_job_id,
        amount_usd=amount_usd,
        actual_usd=None,
        status=ReservationStatus.RESERVED,
        created_at=instant,
        updated_at=instant,
    )
    session.add(reservation)
    session.flush()
    return reservation


def reconcile_reservation(
    session: Session,
    reservation_id: UUID,
    *,
    actual_usd: Decimal | None,
    now: datetime | None = None,
) -> AIBudgetReservation:
    instant = now or utcnow()
    row = session.scalars(
        select(AIBudgetReservation)
        .where(AIBudgetReservation.id == reservation_id)
        .with_for_update()
    ).one()
    row.actual_usd = actual_usd
    row.status = ReservationStatus.CONSUMED
    row.updated_at = instant
    session.flush()
    return row


def release_reservation(
    session: Session,
    reservation_id: UUID,
    *,
    now: datetime | None = None,
) -> AIBudgetReservation:
    instant = now or utcnow()
    row = session.scalars(
        select(AIBudgetReservation)
        .where(AIBudgetReservation.id == reservation_id)
        .with_for_update()
    ).one()
    if row.status == ReservationStatus.RESERVED:
        row.status = ReservationStatus.RELEASED
        row.actual_usd = Decimal(0)
        row.updated_at = instant
        session.flush()
    return row


def settle_failed_call(
    session: Session, reservation_id: UUID, error: Exception, *, profile: ProviderProfile
) -> None:
    """Keep potentially billed calls against the cap even without valid output."""
    if profile == ProviderProfile.MOCK:
        release_reservation(session, reservation_id)
    elif isinstance(error, AIProviderError) and error.code in {
        "invalid_output",
        "output_truncated",
        "content_blocked",
    }:
        reconcile_reservation(session, reservation_id, actual_usd=None)
    elif (
        not isinstance(error, AIProviderError)
        or error.code in {"network", "timeout", "unavailable"}
        or "submit_ambiguous" in error.diagnostics
    ):
        mark_reservation_uncertain(session, reservation_id)
    else:
        release_reservation(session, reservation_id)


def mark_reservation_uncertain(
    session: Session,
    reservation_id: UUID,
    *,
    now: datetime | None = None,
) -> AIBudgetReservation:
    instant = now or utcnow()
    row = session.scalars(
        select(AIBudgetReservation)
        .where(AIBudgetReservation.id == reservation_id)
        .with_for_update()
    ).one()
    row.status = ReservationStatus.UNCERTAIN
    row.updated_at = instant
    session.flush()
    return row


def run_spend_usd(session: Session, workflow_run_id: UUID) -> Decimal:
    rows = list(
        session.scalars(
            select(AIBudgetReservation).where(
                AIBudgetReservation.workflow_run_id == workflow_run_id
            )
        )
    )
    return _reserved_total(rows)


@dataclass(frozen=True)
class StageBudgetContext:
    workflow_run_id: UUID
    stage_job_id: UUID
    reservation_id: UUID


_stage_budget_ctx: ContextVar[StageBudgetContext | None] = ContextVar(
    "stage_budget_ctx", default=None
)


def get_stage_budget() -> StageBudgetContext | None:
    return _stage_budget_ctx.get()


def set_stage_budget(ctx: StageBudgetContext | None) -> Token[StageBudgetContext | None]:
    return _stage_budget_ctx.set(ctx)


def reset_stage_budget(token: Token[StageBudgetContext | None]) -> None:
    _stage_budget_ctx.reset(token)
