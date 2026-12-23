"""Queue worker for face swap prompt generation and status synchronization."""

import json
from collections.abc import Awaitable, Callable
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError, VisionProvider
from app.ai.registry import build_providers
from app.core.settings import Settings, ai_live_ready
from app.face_swap.finishing import (
    SEPARATION_PROMPT,
    finish_face_swap_outputs,
    largest_size_inches,
)
from app.face_swap.prompting import build_options_note, write_prompt
from app.face_swap.templates import process_next_face_template
from app.imagegen.provider import validate_image
from app.intelligence.images import DownloadOutcome, download_product_image
from app.models import (
    FaceSwap,
    FaceTemplate,
    ImageGeneration,
    PersonalizationConfig,
    ProductSpec,
    ProductImage,
    utcnow,
)
from app.schemas.enums import ProviderProfile, WorkflowMode
from app.storage import ObjectStore

LEASE_SECONDS = 120
MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 60


def create_face_swap_generation(session: Session, row: FaceSwap) -> ImageGeneration:
    """Enqueue a Muse ImageGeneration for a FaceSwap row."""
    assert row.gemini_prompt is not None
    assert row.reference_key is not None
    gen = ImageGeneration(
        id=uuid4(),
        job_type="face_swap",
        mode="reference",
        prompt=row.gemini_prompt,
        repeat=1,
        reference_key=json.dumps([row.reference_key, row.face_key]),
        reference_mime=None,
        idempotency_key=str(uuid4()),
    )
    session.add(gen)
    session.flush()
    row.image_generation_id = gen.id
    row.status = "generating"
    return gen


def create_separation_generation(
    session: Session, row: FaceSwap, face_swap_output_key: str
) -> ImageGeneration:
    """Enqueue a Muse ImageGeneration to separate the design onto #00FF00 green."""
    gen = ImageGeneration(
        id=uuid4(),
        job_type="face_swap_separation",
        mode="reference",
        prompt=SEPARATION_PROMPT,
        repeat=1,
        reference_key=json.dumps([face_swap_output_key]),
        reference_mime=None,
        idempotency_key=str(uuid4()),
    )
    session.add(gen)
    session.flush()
    row.separation_generation_id = gen.id
    row.status = "finishing"
    return gen


def _claim_resend(session: Session, row: FaceSwap, failed_gen_id: object) -> bool:
    claimed_id = session.execute(
        update(FaceSwap)
        .where(
            FaceSwap.id == row.id,
            FaceSwap.muse_resends == 0,
            or_(
                FaceSwap.image_generation_id == failed_gen_id,
                FaceSwap.separation_generation_id == failed_gen_id,
            ),
        )
        .values(muse_resends=FaceSwap.muse_resends + 1)
        .returning(FaceSwap.id)
    ).scalar_one_or_none()
    session.refresh(row)
    return claimed_id is not None


def sync_status(session: Session, row: FaceSwap, *, store: ObjectStore | None = None) -> None:
    """Sync terminal status from linked ImageGenerations onto the FaceSwap row."""
    if row.status == "generating" and row.image_generation_id is not None:
        gen = session.get(ImageGeneration, row.image_generation_id)
        if gen is None:
            return
        if gen.status == "succeeded":
            if row.template_id is not None and gen.outputs:
                create_separation_generation(session, row, gen.outputs[0]["key"])
                return
            row.status = "succeeded"
            row.finished_at = gen.finished_at or utcnow()
        elif gen.status == "failed" and (gen.error or {}).get("muse_code") == "NOT_ACCEPTED":
            if row.muse_resends == 0 and row.gemini_prompt and row.reference_key:
                if _claim_resend(session, row, gen.id):
                    create_face_swap_generation(session, row)
                return
            row.status = "failed"
            row.error = gen.error or {
                "code": gen.status,
                "message": f"Image generation {gen.status}.",
            }
            row.finished_at = gen.finished_at or utcnow()
        elif gen.status in ("failed", "ambiguous", "canceled"):
            row.status = "failed"
            row.error = gen.error or {
                "code": gen.status,
                "message": f"Image generation {gen.status}.",
            }
            row.finished_at = gen.finished_at or utcnow()
        return

    if row.status == "finishing" and row.separation_generation_id is not None:
        sep = session.get(ImageGeneration, row.separation_generation_id)
        if sep is None:
            return
        if sep.status == "failed" and (sep.error or {}).get("muse_code") == "NOT_ACCEPTED":
            if row.muse_resends == 0 and sep.reference_key:
                if _claim_resend(session, row, sep.id):
                    refs = json.loads(sep.reference_key)
                    create_separation_generation(session, row, refs[0])
                return
            row.status = "failed"
            row.error = sep.error or {"code": sep.status, "message": f"Separation {sep.status}."}
            row.finished_at = sep.finished_at or utcnow()
        elif sep.status in ("failed", "ambiguous", "canceled"):
            row.status = "failed"
            row.error = sep.error or {"code": sep.status, "message": f"Separation {sep.status}."}
            row.finished_at = sep.finished_at or utcnow()
        elif sep.status == "succeeded" and sep.outputs and store is not None:
            tpl = session.get(FaceTemplate, row.template_id) if row.template_id else None
            spec = session.scalar(select(ProductSpec).where(ProductSpec.product_id == row.product_id))
            inches = largest_size_inches(
                {"size_variants": spec.size_variants or []} if spec is not None else None
            )
            sep_bytes = store.get(sep.outputs[0]["key"])
            print_key, white_key, mockup_key, meta = finish_face_swap_outputs(
                store,
                sep_bytes,
                name_text=row.name_text,
                text_box=tpl.text_box if tpl else None,
                font_name=tpl.font if tpl else None,
                text_color_hex=tpl.text_color_hex if tpl else None,
                inches=inches,
                mockup_files=tpl.mockup_files if tpl else None,
            )
            row.print_key = print_key
            row.white_key = white_key
            row.mockup_key = mockup_key
            row.print_meta = meta
            row.status = "succeeded"
            row.finished_at = utcnow()


def _fail_row(
    session: Session,
    row: FaceSwap,
    code: str,
    message: str,
    *,
    retryable: bool = False,
) -> None:
    now = utcnow()
    row.lease_owner = None
    row.lease_until = None
    if retryable and row.attempt < MAX_ATTEMPTS:
        row.available_at = now + timedelta(seconds=RETRY_DELAY_SECONDS)
        return
    row.status = "failed"
    row.error = {"code": code, "message": message}
    row.finished_at = now


async def process_next_face_swap(
    sessions: Callable[[], Session],
    settings: Settings,
    store: ObjectStore,
    owner: str,
    *,
    vision: VisionProvider | None = None,
    download: Callable[..., Awaitable[DownloadOutcome]] = download_product_image,
) -> bool:
    """Lease one prompting FaceSwap, generate its prompt, and enqueue ImageGeneration."""
    if await process_next_face_template(
        sessions, settings, store, owner, vision=vision, download=download
    ):
        return True

    now = utcnow()
    with sessions() as session, session.begin():
        stale_rows = list(
            session.scalars(
                select(FaceSwap)
                .join(ImageGeneration, FaceSwap.image_generation_id == ImageGeneration.id)
                .where(
                    FaceSwap.status == "generating",
                    ImageGeneration.status.in_(("succeeded", "failed", "ambiguous", "canceled")),
                )
                .limit(10)
            )
        )
        for stale_row in stale_rows:
            sync_status(session, stale_row, store=store)

        finishing_rows = list(
            session.scalars(
                select(FaceSwap)
                .join(ImageGeneration, FaceSwap.separation_generation_id == ImageGeneration.id)
                .where(
                    FaceSwap.status == "finishing",
                    ImageGeneration.status.in_(("succeeded", "failed", "ambiguous", "canceled")),
                )
                .limit(10)
            )
        )
        for fin_row in finishing_rows:
            sync_status(session, fin_row, store=store)

    with sessions() as session, session.begin():
        row = session.scalar(
            select(FaceSwap)
            .where(
                FaceSwap.status == "prompting",
                FaceSwap.available_at <= now,
                or_(FaceSwap.lease_until.is_(None), FaceSwap.lease_until < now),
            )
            .order_by(FaceSwap.available_at, FaceSwap.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None or not isinstance(row, FaceSwap):
            return False
        if row.attempt >= MAX_ATTEMPTS:
            row.status = "failed"
            row.error = {
                "code": "attempts_exhausted",
                "message": "Maximum attempts exhausted.",
            }
            row.finished_at = now
            row.lease_owner = None
            row.lease_until = None
            return True
        row.attempt += 1
        row.lease_owner = owner
        row.lease_until = now + timedelta(seconds=LEASE_SECONDS)
        face_swap_id = row.id
        product_image_id = row.product_image_id
        reference_key = row.reference_key
        face_key = row.face_key
        tpl_row = session.get(FaceTemplate, row.template_id) if row.template_id else None
        options_note = build_options_note(tpl_row.options if tpl_row else None, row.options)

    if reference_key is None:
        if not settings.crawl_live_enabled:
            with sessions() as session, session.begin():
                row = session.get(FaceSwap, face_swap_id)
                if row is not None:
                    _fail_row(
                        session,
                        row,
                        "live_fetch_disabled",
                        "Live crawl is disabled.",
                    )
            return True

        outcome = await download(sessions, settings, store, product_image_id)
        if outcome == "deferred":
            with sessions() as session, session.begin():
                row = session.get(FaceSwap, face_swap_id)
                if row is not None:
                    row.lease_owner = None
                    row.lease_until = None
                    row.available_at = utcnow() + timedelta(seconds=RETRY_DELAY_SECONDS)
                    row.attempt = max(0, row.attempt - 1)
            return True
        if outcome == "failed":
            with sessions() as session, session.begin():
                row = session.get(FaceSwap, face_swap_id)
                if row is not None:
                    _fail_row(
                        session,
                        row,
                        "reference_download_failed",
                        "Failed to download product reference image.",
                    )
            return True
        with sessions() as session, session.begin():
            pimg = session.get(ProductImage, product_image_id)
            row = session.get(FaceSwap, face_swap_id)
            if pimg is None or not pimg.storage_key:
                if row is not None:
                    _fail_row(
                        session,
                        row,
                        "reference_download_failed",
                        "Downloaded product image has no storage_key.",
                    )
                return True
            reference_key = pimg.storage_key
            if row is not None:
                row.reference_key = reference_key

    try:
        if vision is None:
            ready, reason = ai_live_ready(settings)
            if not ready:
                raise AIProviderError("disabled")
            vision = build_providers(
                settings, ProviderProfile.CONFIGURED, mode=WorkflowMode.LIVE
            ).vision

        reference_bytes = store.get(reference_key)
        face_bytes = store.get(face_key)
        try:
            reference_mime = validate_image(reference_bytes)
            face_mime = validate_image(face_bytes)
        except ValueError as exc:
            with sessions() as session, session.begin():
                row = session.get(FaceSwap, face_swap_id)
                if row is not None:
                    _fail_row(session, row, "invalid_image", str(exc))
            return True
        prompt_result = await write_prompt(
            sessions,
            settings,
            face_swap_id,
            vision,
            reference_bytes,
            face_bytes,
            reference_mime=reference_mime,  # type: ignore[arg-type]
            face_mime=face_mime,  # type: ignore[arg-type]
            options_note=options_note,
        )
    except AIProviderError as exc:
        with sessions() as session, session.begin():
            row = session.get(FaceSwap, face_swap_id)
            if row is not None:
                _fail_row(
                    session,
                    row,
                    exc.code,
                    str(exc),
                    retryable=exc.retryable or exc.code == "rate_limited",
                )
        return True
    except Exception as exc:
        with sessions() as session, session.begin():
            row = session.get(FaceSwap, face_swap_id)
            if row is not None:
                _fail_row(session, row, "face_swap_failed", str(exc))
        return True

    with sessions() as session, session.begin():
        row = session.get(FaceSwap, face_swap_id)
        if row is None:
            return True
        row.gemini_prompt = prompt_result.prompt
        row.target_note = prompt_result.target_note
        create_face_swap_generation(session, row)
        row.lease_owner = None
        row.lease_until = None
        sync_status(session, row)
    return True
