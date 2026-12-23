"""Gemini vision prompt builder for one-line face swap instructions."""

from collections.abc import Callable
from typing import Any, Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy.orm import Session

from app.ai.base import VisionProvider
from app.ai.budget import (
    compute_gemini_cost,
    estimate_gemini_cost,
    reconcile_reservation,
    reserve_budget,
    settle_failed_call,
)
from app.ai.json_repair import validate_structured
from app.ai.usage import record_usage_event
from app.core.settings import Settings
from app.schemas.ai import ProviderImage, StructuredResult, VisionRequest
from app.schemas.enums import DataOrigin, ProviderProfile
from app.schemas.extraction import Contract

MimeType = Literal["image/png", "image/jpeg", "image/webp"]

SYSTEM_INSTRUCTION = (
    "Image 1 is a product design and image 2 is a customer photo. "
    "Write ONE short English instruction for an image editor that receives image 1 and image 2: "
    "put the face from image 2 onto the main character of image 1 (if there are several characters, "
    "identify the target character by visible traits such as position, clothing, or hair); "
    "keep everything else in image 1 exactly the same (art style, colours, text, background, pose, "
    "composition); the face should be drawn in image 1's style. "
    "When the data block lists customer choices, the instruction must also apply each of them "
    "explicitly: a background/design colour choice recolours the design's main background colour "
    "areas to that colour (name it and give its hex), a skin tone choice sets the character's "
    "visible skin (face, neck, arms, hands) to that tone; nothing else changes. Output only JSON."
)


class FaceSwapPromptV1(Contract):
    """Structured one-line prompt for Muse face swap."""

    prompt: str = Field(min_length=1, max_length=400)
    target_note: str = Field(default="", max_length=200)


def build_request(
    reference: bytes,
    reference_mime: MimeType,
    face: bytes,
    face_mime: MimeType,
    *,
    untrusted_data_blocks: list[str] | None = None,
) -> VisionRequest:
    """Build a VisionRequest with [product_photo, customer_photo] in exact order."""
    return VisionRequest(
        system_instruction=SYSTEM_INSTRUCTION,
        untrusted_data_blocks=untrusted_data_blocks or [],
        images=[
            ProviderImage(data=reference, mime=reference_mime),
            ProviderImage(data=face, mime=face_mime),
        ],
        response_json_schema=FaceSwapPromptV1.model_json_schema(),
        max_output_tokens=400,
    )


async def _budgeted_analyze(
    sessions: Callable[[], Session],
    settings: Settings,
    face_swap_id: UUID,
    vision: VisionProvider,
    request: VisionRequest,
    *,
    operation: str,
) -> StructuredResult:
    profile = ProviderProfile.CONFIGURED
    with sessions() as session, session.begin():
        reservation = reserve_budget(
            session,
            settings=settings,
            profile=profile,
            amount_usd=estimate_gemini_cost(settings, profile),
            workflow_run_id=None,
            run_budget_usd=None,
        )
        reservation_id = reservation.id

    try:
        result = await vision.analyze(request)
    except Exception as exc:
        with sessions() as session, session.begin():
            settle_failed_call(session, reservation_id, exc, profile=profile)
        raise

    amount, cost_status = compute_gemini_cost(settings, result.usage, profile)
    with sessions() as session, session.begin():
        reconcile_reservation(session, reservation_id, actual_usd=amount)
        record_usage_event(
            session,
            operation=operation,
            provider=result.provider,
            model=result.model,
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            cost_status=cost_status,
            cost_usd=amount,
            usage=result.usage,
            workflow_run_id=None,
            entity_id=face_swap_id,
        )
    return result


def build_options_note(
    template_options: list[dict[str, Any]] | None, chosen: dict[str, str] | None
) -> str | None:
    """Describe the customer's option choices for Gemini (label, kind, hex, description)."""
    if not template_options or not chosen:
        return None
    lines = []
    for option in template_options:
        key = chosen.get(str(option.get("field_key")))
        choice = next((c for c in option.get("choices") or [] if c.get("key") == key), None)
        if choice is None:
            continue
        is_skin_tone = (
            "skin" in str(option.get("kind") or "").lower()
            or "skin" in str(option.get("label") or "").lower()
            or "skin" in str(option.get("field_key") or "").lower()
        )
        detail = ", ".join(
            part
            for part in (
                str(choice.get("label") or ""),
                "" if is_skin_tone else str(choice.get("hex") or ""),
                str(choice.get("description") or ""),
            )
            if part
        )
        lines.append(f"- {option.get('kind', 'other')} ({option.get('label', '')}): {detail}")
    if not lines:
        return None
    return "Customer choices to apply:\n" + "\n".join(lines)


async def write_prompt(
    sessions: Callable[[], Session],
    settings: Settings,
    face_swap_id: UUID,
    vision: VisionProvider,
    reference: bytes,
    face: bytes,
    *,
    reference_mime: MimeType = "image/png",
    face_mime: MimeType = "image/png",
    options_note: str | None = None,
) -> FaceSwapPromptV1:
    """Call Gemini vision under the USD budget ledger and return a validated one-line prompt."""
    blocks = [options_note] if options_note else []
    request = build_request(
        reference, reference_mime, face, face_mime, untrusted_data_blocks=blocks
    )
    result = await _budgeted_analyze(
        sessions,
        settings,
        face_swap_id,
        vision,
        request,
        operation="face_swap_prompt",
    )

    async def _repair(raw: str, diagnostics: list[str]) -> str:
        repair_request = build_request(
            reference,
            reference_mime,
            face,
            face_mime,
            untrusted_data_blocks=[
                *blocks,
                f"Validation diagnostics: {'; '.join(diagnostics)}",
                raw,
            ],
        )
        repair_result = await _budgeted_analyze(
            sessions,
            settings,
            face_swap_id,
            vision,
            repair_request,
            operation="face_swap_prompt_repair",
        )
        return repair_result.raw_text

    parsed = await validate_structured(result.raw_text, FaceSwapPromptV1, repair=_repair)
    return FaceSwapPromptV1(
        prompt=" ".join(parsed.prompt.split())[:400],
        target_note=" ".join(parsed.target_note.split())[:200],
    )
