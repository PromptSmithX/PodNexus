"""Source-independent generate_image jobs drained by the existing Postgres worker.

The durable submitting marker is committed before any submit bytes leave the process.
After a crash it becomes ambiguous; known job IDs are polled again without resubmission.
"""

import asyncio
import time
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.imagegen.provider import Provider, ProviderError, get_provider, map_error, validate_image
from app.models import ImageGeneration, utcnow
from app.storage import ObjectStore, content_key


async def process_next(
    sessions: Callable[[], Session],
    settings: Settings,
    store: ObjectStore,
    owner: str,
    *,
    provider: Provider | None = None,
    poll_interval: float = 2,
) -> bool:
    with sessions() as session, session.begin():
        item = session.scalar(
            select(ImageGeneration)
            .where(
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
        item.lease_owner = owner
        item.lease_until = utcnow() + timedelta(seconds=settings.muse_poll_deadline_seconds + 120)
        item.attempt += 1
        generation_id = item.id
        session.flush()
        session.expunge(item)

    def save(**fields: object) -> None:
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
                raise ProviderError("provider_error")
            for key, value in fields.items():
                setattr(current, key, value)

    submission_started = False
    try:
        bridge = provider or get_provider(settings)
        if not item.muse_job_ids:
            body: dict[str, object] = {
                "kind": "image",
                "mode": item.mode,
                "prompt": item.prompt,
                "repeat": item.repeat,
                "account": "auto",
            }
            if item.reference_key:
                body["reference_id"] = await bridge.reference(
                    store.get(item.reference_key), item.reference_mime or "image/png"
                )
            save(status="submitting", lease_until=utcnow() + timedelta(seconds=120))
            submission_started = True
            item.muse_job_ids = await bridge.submit(body, item.idempotency_key)
            save(status="running", muse_job_ids=item.muse_job_ids)
        outputs: list[dict[str, object]] = []
        deadline = time.monotonic() + settings.muse_poll_deadline_seconds
        for job_id in item.muse_job_ids:
            poll_attempt = 0
            while True:
                # Each bridge call has a shorter deadline than this renewed lease.
                save(lease_until=utcnow() + timedelta(seconds=120))
                if time.monotonic() >= deadline:
                    raise ProviderError("deadline_exceeded")
                try:
                    job = await bridge.job(job_id)
                except ProviderError as exc:
                    if not exc.retryable:
                        raise
                    poll_attempt += 1
                    await asyncio.sleep(min(30, 2 ** min(poll_attempt, 5)))
                    continue
                state = job.get("status")
                if state in {"queued", "running"}:
                    await asyncio.sleep(poll_interval)
                    continue
                if state in {"needs_review", None} or state not in {
                    "succeeded",
                    "failed",
                    "cancelled",
                }:
                    raise ProviderError("submit_ambiguous")
                if state == "failed":
                    raise ProviderError(map_error((job.get("error") or {}).get("code", "")))
                if state == "cancelled":
                    save(
                        status="canceled", finished_at=utcnow(), lease_owner=None, lease_until=None
                    )
                    return True
                assets = [
                    o
                    for o in job.get("outputs", [])
                    if o.get("kind") == "image"
                    and o.get("available") is not False
                    and isinstance(o.get("asset_id"), str)
                ]
                if not assets:
                    raise ProviderError("output_missing")
                for asset in assets:
                    for attempt in range(3):
                        save(lease_until=utcnow() + timedelta(seconds=120))
                        try:
                            data, mime = await bridge.asset(asset["asset_id"])
                            break
                        except ProviderError as exc:
                            if not exc.retryable or attempt == 2:
                                raise
                            await asyncio.sleep(2**attempt)
                    mime = validate_image(data, mime)
                    key = content_key(data)
                    store.put(key, data)
                    outputs.append({"key": key, "mime": mime, "size": len(data)})
                break
        save(
            status="succeeded",
            outputs=outputs,
            error=None,
            finished_at=utcnow(),
            lease_owner=None,
            lease_until=None,
        )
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
        # Only a definite connection failure can safely return to the submit queue.
        if failure.retryable and not item.muse_job_ids and item.attempt < 3:
            save(
                status="queued",
                available_at=utcnow() + timedelta(seconds=2**item.attempt),
                lease_owner=None,
                lease_until=None,
            )
        else:
            save(
                status="ambiguous" if failure.code == "submit_ambiguous" else "failed",
                error={"code": failure.code, "message": str(failure)},
                finished_at=utcnow(),
                lease_owner=None,
                lease_until=None,
            )
    return True
