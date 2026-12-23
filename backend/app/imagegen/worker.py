"""Durable image-generation ticks: submit, one poll, or one output download.

Every tick releases its lease; available_at schedules the next step so a long Muse
job does not occupy the crawl worker while waiting. A durable submitting marker
still prevents replay after an uncertain send or a process crash.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select, true
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.imagegen.provider import (
    HostProvider,
    MockProvider,
    Provider,
    ProviderError,
    decode_reference_keys,
    get_provider,
    map_error,
    validate_image,
)
from app.models import (
    ArtworkPlan,
    ArtworkTask,
    IdeaRevision,
    IdeaVisual,
    ImageGeneration,
    ProductIdea,
    WorkflowRun,
    utcnow,
)
from app.storage import ObjectStore, content_key


class LeaseLost(Exception):
    pass


def _artwork_canceled(session: Session, generation_id: UUID) -> bool:
    run = session.scalar(
        select(WorkflowRun)
        .join(ArtworkPlan, ArtworkPlan.workflow_run_id == WorkflowRun.id)
        .join(ArtworkTask, ArtworkTask.plan_id == ArtworkPlan.id)
        .where(ArtworkTask.image_generation_id == generation_id)
        .with_for_update(of=WorkflowRun)
    )
    return run is not None and (run.cancel_requested_at is not None or run.status == "canceled")


async def process_next(
    sessions: Callable[[], Session],
    settings: Settings,
    store: ObjectStore,
    owner: str,
    *,
    provider: Provider | None = None,
    poll_interval: float = 2,
    workflow_run_id: UUID | None = None,
) -> bool:
    with sessions() as session, session.begin():
        scope = (
            or_(
                ImageGeneration.id.in_(
                    select(IdeaVisual.image_generation_id)
                    .join(IdeaRevision, IdeaRevision.id == IdeaVisual.idea_revision_id)
                    .join(ProductIdea, ProductIdea.id == IdeaRevision.idea_id)
                    .where(ProductIdea.workflow_run_id == workflow_run_id)
                ),
                ImageGeneration.id.in_(
                    select(ArtworkTask.image_generation_id)
                    .join(ArtworkPlan, ArtworkPlan.id == ArtworkTask.plan_id)
                    .where(ArtworkPlan.workflow_run_id == workflow_run_id)
                ),
            )
            if workflow_run_id is not None
            else true()
        )
        item = session.scalar(
            select(ImageGeneration)
            .where(
                scope,
                ImageGeneration.status.in_(["queued", "submitting", "running"]),
                ImageGeneration.available_at <= utcnow(),
                or_(ImageGeneration.lease_until.is_(None), ImageGeneration.lease_until <= utcnow()),
            )
            .order_by(ImageGeneration.created_at, ImageGeneration.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if item is None:
            return False
        if (
            item.job_type == "generate_artwork"
            and not item.muse_job_ids
            and _artwork_canceled(session, item.id)
        ):
            item.status = "canceled"
            item.finished_at = utcnow()
            item.lease_owner = item.lease_until = None
            return True
        if item.status == "submitting" and not item.muse_job_ids:
            item.status = "ambiguous"
            item.error = {
                "code": "submit_ambiguous",
                "message": str(ProviderError("submit_ambiguous")),
            }
            item.finished_at = utcnow()
            item.lease_owner = None
            item.lease_until = None
            return True
        if item.muse_job_ids:
            item.status = "running"
            # Compatibility with a job accepted by an earlier worker version.
            item.poll_deadline_at = item.poll_deadline_at or utcnow() + timedelta(
                seconds=settings.muse_poll_deadline_seconds
            )
        item.lease_owner = owner
        item.lease_until = utcnow() + timedelta(seconds=120)
        generation_id = item.id
        session.flush()
        session.expunge(item)

    def save(**fields: object) -> None:
        halted = False
        with sessions() as session, session.begin():
            current = session.scalar(
                select(ImageGeneration).where(ImageGeneration.id == generation_id).with_for_update()
            )
            if (
                current is None
                or current.lease_owner != owner
                or current.lease_until is None
                or current.lease_until <= utcnow()
            ):
                raise LeaseLost()
            if (
                fields.get("status") == "submitting"
                and current.job_type == "generate_artwork"
                and _artwork_canceled(session, generation_id)
            ):
                current.status = "canceled"
                current.finished_at = utcnow()
                current.lease_owner = current.lease_until = None
                halted = True
            else:
                for key, value in fields.items():
                    setattr(current, key, value)
        if halted:
            raise LeaseLost()

    def defer(delay: float = poll_interval, **fields: object) -> None:
        save(
            status="running",
            available_at=utcnow() + timedelta(seconds=delay),
            lease_owner=None,
            lease_until=None,
            **fields,
        )

    submission_started = False
    phase = "submit"
    muse_code: str | None = None
    try:
        bridge = (
            provider
            if provider is not None
            else MockProvider()
            if item.provider == "mock"
            else HostProvider(settings)
            if item.job_type == "generate_artwork"
            else get_provider(settings)
        )
        if not item.muse_job_ids:
            body: dict[str, object] = {
                "kind": "image",
                "mode": item.mode,
                "prompt": item.prompt,
                "repeat": item.repeat,
                "account": "auto",
            }
            if item.reference_key:
                references = []
                for key in decode_reference_keys(item.reference_key):
                    reference_data = store.get(key)
                    references.append(
                        await bridge.reference(reference_data, validate_image(reference_data))
                    )
                if len(references) == 1:
                    body["reference_id"] = references[0]
                else:
                    body["reference_ids"] = references
            deadline = utcnow() + timedelta(seconds=settings.muse_poll_deadline_seconds)
            save(
                status="submitting",
                lease_until=utcnow() + timedelta(seconds=120),
                poll_deadline_at=deadline,
            )
            submission_started = True
            item.muse_job_ids = await bridge.submit(body, item.idempotency_key)
            defer(muse_job_ids=item.muse_job_ids, attempt=0)
            return True

        if item.poll_deadline_at is None or utcnow() >= item.poll_deadline_at:
            raise ProviderError("deadline_exceeded")
        results = dict(item.muse_results)
        pending_job = next((job_id for job_id in item.muse_job_ids if job_id not in results), None)
        if pending_job is not None:
            phase = "poll"
            job = await bridge.job(pending_job)
            state = job.get("status")
            if state in {"queued", "running"}:
                defer(attempt=0)
                return True
            if state == "needs_review" and _in_review_grace(job, settings):
                # Muse4AI could not confirm the send; it often settles (or a person imports
                # the result) within minutes. Keep watching before treating it as ambiguous.
                defer(max(poll_interval, 15.0), attempt=0)
                return True
            if state == "failed":
                raw_code = str((job.get("error") or {}).get("code") or "")
                muse_code = raw_code or None
                raise ProviderError(map_error(raw_code))
            if state == "cancelled":
                save(status="canceled", finished_at=utcnow(), lease_owner=None, lease_until=None)
                return True
            if state != "succeeded":
                raise ProviderError("submit_ambiguous")
            assets = [
                o["asset_id"]
                for o in job.get("outputs", [])
                if o.get("kind") == "image"
                and o.get("available") is not False
                and isinstance(o.get("asset_id"), str)
            ]
            if not assets:
                raise ProviderError("output_missing")
            results[pending_job] = assets
            defer(0, muse_results=results, attempt=0)
            return True

        # Successful status checks were persisted on earlier ticks. Download only
        # one asset now, preserving partial outputs across crashes/retryable errors.
        asset_ids = list(dict.fromkeys(asset for ids in results.values() for asset in ids))
        downloaded = {o.get("asset_id") for o in item.outputs}
        pending_asset = next((asset for asset in asset_ids if asset not in downloaded), None)
        outputs = list(item.outputs)
        if pending_asset is not None:
            phase = "download"
            data, mime = await bridge.asset(pending_asset)
            mime = validate_image(data, mime)
            key = content_key(data)
            store.put(key, data)
            outputs.append({"asset_id": pending_asset, "key": key, "mime": mime, "size": len(data)})
        if len(outputs) < len(asset_ids):
            defer(0, outputs=outputs, attempt=0)
        else:
            save(
                status="succeeded",
                outputs=outputs,
                error=None,
                finished_at=utcnow(),
                lease_owner=None,
                lease_until=None,
                attempt=0,
            )
    except LeaseLost:
        return True
    except Exception as error:
        failure = (
            error
            if isinstance(error, ProviderError)
            else ProviderError(
                "submit_ambiguous"
                if submission_started and not item.muse_job_ids
                else "provider_error"
            )
        )
        failures = item.attempt + 1
        if (
            submission_started
            and not item.muse_job_ids
            and failure.retryable
            and failure.code not in {"bridge_unreachable", "rate_limited"}
        ):
            failure = ProviderError("submit_ambiguous")
        try:
            # Polls can retry up to the persisted deadline; upload/submit/download
            # transient failures have a separate bounded sequence of three tries.
            max_tries = 5 if failure.code == "rate_limited" else 3
            if failure.retryable and (phase == "poll" or failures < max_tries):
                delay = (
                    min(120, 15 * failures)
                    if failure.code == "rate_limited"
                    else min(30, 2 ** min(failures, 5))
                )
                save(
                    status="running" if item.muse_job_ids else "queued",
                    available_at=utcnow() + timedelta(seconds=delay),
                    attempt=failures,
                    lease_owner=None,
                    lease_until=None,
                )
            else:
                err: dict[str, str] = {
                    "code": "BLOCKED_MUSE_AUTH"
                    if item.job_type == "generate_artwork" and failure.code == "needs_login"
                    else failure.code,
                    "message": str(failure),
                }
                if muse_code is not None:
                    err["muse_code"] = muse_code
                save(
                    status="ambiguous" if failure.code == "submit_ambiguous" else "failed",
                    error=err,
                    finished_at=utcnow(),
                    lease_owner=None,
                    lease_until=None,
                )
        except LeaseLost:
            return True
    return True


def _in_review_grace(job: dict[str, object], settings: Settings) -> bool:
    """True while a Muse job marked needs_review is younger than the review grace."""
    raw = job.get("updated_at") or job.get("created_at")
    try:
        since = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return False
    return (utcnow() - since).total_seconds() < settings.muse_review_grace_seconds
