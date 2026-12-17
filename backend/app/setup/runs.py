from importlib import import_module
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import (
    ArtworkPlan,
    ArtworkTask,
    ArtworkTaskAttempt,
    MarketProduct,
    WorkflowRun,
    WorkflowStageJob,
)
from app.schemas.enums import DataOrigin, RunProfile, StageState, WorkflowStatus
from app.setup.errors import SetupError
from app.setup.profiles import build_profile, ensure_offline_isolated
from app.workflows import engine


def _seed_offline_once(session: Session, settings: Settings) -> None:
    """Seed SYNTHETIC fixtures on the first offline run; `setup` never seeds them."""
    if session.scalar(
        select(MarketProduct.id).where(MarketProduct.data_origin == DataOrigin.FIXTURE).limit(1)
    ):
        return
    seed_offline = import_module("app.cli").seed_offline
    bind = session.get_bind()
    seed_offline(lambda: Session(bind=bind, expire_on_commit=False), settings=settings)


PROVIDER_SIDE_CODES = {"quota_limited", "bridge_unreachable"}


def _may_resume(session: Session, task: ArtworkTask) -> bool:
    """Operator resume grants exactly one extra attempt beyond ``max_attempts``.

    Only when the last recorded failure was retryable; ambiguous tasks are never auto-retried.
    """
    if task.state == "ambiguous":
        return False
    error = session.scalar(
        select(ArtworkTaskAttempt.error)
        .where(ArtworkTaskAttempt.task_id == task.id)
        .order_by(ArtworkTaskAttempt.attempt.desc())
        .limit(1)
    )
    if not (isinstance(error, dict) and error.get("retryable") is True):
        return False
    # Provider-side limits (Muse quota/rate limit, bridge down) say nothing about the
    # artwork, so they never use up the operator's resume.
    if error.get("code") in PROVIDER_SIDE_CODES:
        return True
    return task.attempt <= task.max_attempts


def start_run(
    session: Session,
    settings: Settings,
    *,
    profile: RunProfile | str,
    actor: str,
    idempotency_key: str | None,
    product_ids: list[UUID] | None = None,
) -> WorkflowRun:
    if RunProfile(profile) == RunProfile.OFFLINE:
        ensure_offline_isolated(session)
        _seed_offline_once(session, settings)
    if idempotency_key:
        # Serialize identical requests before checking; engine owns the unique key.
        session.execute(
            select(
                func.pg_advisory_xact_lock(func.hashtextextended("setup-run:" + idempotency_key, 0))
            )
        )
        existing = session.scalar(
            select(WorkflowRun).where(WorkflowRun.idempotency_key == idempotency_key)
        )
        if existing:
            return existing
    body = build_profile(session, settings, profile)
    if product_ids:
        body = body.model_copy(
            update={"market_product_ids": product_ids, "max_candidates": len(product_ids)}
        )
    run = engine.create_run(
        session, body, actor=actor, settings=settings, idempotency_key=idempotency_key
    )
    sync = import_module("app.suppliers.sync")
    if body.profile == RunProfile.OFFLINE:
        supplier = sync.ensure_printify_fixture_supplier(session)
        sync.request_sync(session, supplier.id, trigger="run", workflow_run_id=run.id)
    else:
        supplier = sync.ensure_printify_supplier(session)
        # Same freshness rule as the scheduler: reuse a catalog synced recently.
        if sync.sync_freshness(session, supplier.id, settings)["stale"]:
            sync.request_sync(session, supplier.id, trigger="run", workflow_run_id=run.id)
    return run


def resume_run(session: Session, run_id: UUID, *, actor: str) -> WorkflowRun:
    run = session.scalar(select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update())
    if run is None:
        raise SetupError(
            "not_found", "Không tìm thấy lượt chạy.", "Kiểm tra run-id.", status=404, run_id=run_id
        )
    if run.status in {WorkflowStatus.SUCCEEDED, WorkflowStatus.CANCELED}:
        raise SetupError(
            "nothing_to_resume",
            "Không có công việc có thể tiếp tục.",
            "Xem trạng thái hoặc tạo lượt chạy mới.",
            run_id=run_id,
            retryable=False,
        )
    tasks = list(
        session.scalars(
            select(ArtworkTask)
            .join(ArtworkPlan)
            .where(
                ArtworkPlan.workflow_run_id == run_id,
                ArtworkTask.state.in_(["failed", "blocked"]),
            )
            .with_for_update(of=ArtworkTask)
        )
    )
    retried = 0
    if tasks:
        executor = import_module("app.artwork.executor")
        for task in tasks:
            # Dependency-blocked tasks are reset by retry_task for their root only.
            if task.state not in {"failed", "blocked"}:
                continue
            if task.root_task_key and task.root_task_key != task.task_key:
                continue
            if not _may_resume(session, task):
                continue
            executor.retry_task(
                session, task.plan_id, task.task_key, confirm_ambiguous=False, actor=actor
            )
            retried += 1
    jobs = list(
        session.scalars(
            select(WorkflowStageJob)
            .where(
                WorkflowStageJob.run_id == run_id,
                WorkflowStageJob.state.in_([StageState.FAILED, StageState.BLOCKED]),
            )
            .with_for_update()
        )
    )
    ambiguous_plan_ids = set(
        session.scalars(
            select(ArtworkTask.plan_id)
            .join(ArtworkPlan)
            .where(
                ArtworkPlan.workflow_run_id == run_id,
                ArtworkTask.state == "ambiguous",
            )
        )
    )
    for job in jobs:
        if job.entity_id in ambiguous_plan_ids:
            continue
        if isinstance(job.last_error, dict) and job.last_error.get("retryable") is False:
            continue
        engine.retry_stage_job(session, job.id, confirm_ambiguous=False, actor=actor)
        retried += 1
    if not retried:
        raise SetupError(
            "nothing_to_resume",
            "Không có công việc có thể tiếp tục tự động.",
            "Kiểm tra lỗi; yêu cầu mơ hồ cần xác nhận thủ công.",
            run_id=run_id,
            retryable=False,
        )
    run.status = WorkflowStatus.RUNNING
    run.finished_at = None
    run.error = None
    session.flush()
    return run
