"""Idea-linked Muse visual generation service, prompt builder, and QA rubric."""

import hashlib
import json
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.settings import Settings, get_settings
from app.models import (
    BlankRevision,
    IdeaRevision,
    IdeaVisual,
    ImageGeneration,
    ProductIdea,
    WorkflowRun,
)
from app.schemas.creative import ProductIdeaSpecV1
from app.schemas.enums import DataOrigin, ProviderProfile, VisualRole
from app.schemas.extraction import Contract
from app.storage import LocalObjectStore, ObjectStore

VISUAL_PROMPT_VERSION = "visual_prompts.v1"


class VisualQARubricV1(Contract):
    schema_version: Literal["1.0"] = "1.0"
    safe_region_ok: bool
    subject_count_ok: bool
    unwanted_text_or_watermark: bool
    matches_brief: bool
    verdict: Literal["passed", "flagged", "failed"]
    reasons: list[str] = Field(default_factory=list)


def _sha256_hex(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def build_visual_prompt(
    spec: ProductIdeaSpecV1,
    role: VisualRole,
    *,
    blank: BlankRevision | None = None,
) -> str:
    """Build a Muse prompt (visual_prompts.v1) without competitor refs or final user names."""
    shape = (blank.shape if blank and blank.shape else None) or "standard"
    product_type = (blank.product_type if blank and blank.product_type else None) or "product"
    material = (blank.material if blank and blank.material else None) or "print"
    palette = ", ".join(spec.art_direction.palette) or "balanced"
    sample_label = "sample placeholder name (e.g. 'Alex')"

    if role == VisualRole.CONCEPT_ARTWORK:
        return (
            f"[concept_only] [{VISUAL_PROMPT_VERSION}] Original flat 2D printable artwork on a "
            f"plain neutral canvas matching {shape} {product_type} geometry. "
            f"Style: {spec.art_direction.style}. Pattern: {spec.art_direction.pattern}. "
            f"Palette: {palette}. Typography: {spec.art_direction.typography} using {sample_label} "
            f"(no final customer text). Concept: {spec.concept.story}. "
            f"Niche: {spec.target.niche}. Emotion: {spec.target.emotion}. "
            "No physical product background, no watermark."
        )[:4000]

    return (
        f"[concept_only] [{VISUAL_PROMPT_VERSION}] Clean product mockup of a {shape} "
        f"{material} {product_type} displaying the concept artwork inside the printable area. "
        f"Style: {spec.art_direction.style}. Palette: {palette}. "
        f"Keep physical blank shape and hole intact; no extra product features; "
        f"display {sample_label} only."
    )[:4000]


def _authorized_blank_reference(
    session: Session,
    spec: ProductIdeaSpecV1,
    blank: BlankRevision | None,
) -> tuple[str | None, str | None]:
    """Return an authorized supplier template/blank image key+mime if stored, never competitor."""
    del session, spec
    if blank is not None and isinstance(blank.spec, dict):
        print_data = blank.spec.get("print")
        if isinstance(print_data, dict):
            for region in print_data.get("regions") or []:
                if isinstance(region, dict) and isinstance(region.get("safe_mask_ref"), str):
                    return region["safe_mask_ref"], "image/png"
    return None, None


def _concept_artwork_output_reference(
    session: Session, idea_revision_id: UUID
) -> tuple[str | None, str | None]:
    rows = list(
        session.execute(
            select(ImageGeneration)
            .join(IdeaVisual, IdeaVisual.image_generation_id == ImageGeneration.id)
            .where(
                IdeaVisual.idea_revision_id == idea_revision_id,
                IdeaVisual.role == VisualRole.CONCEPT_ARTWORK,
                ImageGeneration.status == "succeeded",
            )
            .order_by(ImageGeneration.created_at.desc())
        ).scalars()
    )
    for gen in rows:
        for output in gen.outputs or []:
            if isinstance(output, dict) and isinstance(output.get("key"), str):
                mime = output.get("mime") if isinstance(output.get("mime"), str) else "image/png"
                return output["key"], mime
    return None, None


class VisualServiceImpl:
    """VisualService implementation creating idea-linked Muse ImageGeneration rows."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        store: ObjectStore | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.store = store or LocalObjectStore(self.settings.object_storage_path)

    def request_visuals(
        self,
        session: Session,
        idea_revision_id: UUID,
        *,
        roles: list[VisualRole],
        run_id: UUID | None,
    ) -> list[UUID]:
        revision = session.get(IdeaRevision, idea_revision_id)
        if revision is None:
            raise ValueError(f"idea_revision {idea_revision_id} not found")
        idea = session.get(ProductIdea, revision.idea_id)
        if idea is None:
            raise ValueError(f"product_idea {revision.idea_id} not found")

        data_origin: DataOrigin = idea.data_origin
        run: WorkflowRun | None = None
        if run_id is not None:
            run = session.get(WorkflowRun, run_id)
            if run is None:
                raise ValueError(f"workflow_run {run_id} not found")
            if run.data_origin != data_origin:
                raise ValueError("data_origin mismatch between workflow_run and idea")

        spec = ProductIdeaSpecV1.model_validate(revision.spec)
        blank = (
            session.get(BlankRevision, revision.blank_revision_id)
            if revision.blank_revision_id
            else None
        )

        # Count existing visuals for this idea revision and for the run (if any).
        existing_for_idea = (
            session.scalar(
                select(func.count())
                .select_from(IdeaVisual)
                .where(IdeaVisual.idea_revision_id == idea_revision_id)
            )
            or 0
        )
        max_per_idea = self.settings.ai_max_images_per_idea

        run_max_images: int | None = None
        existing_for_run = 0
        if run is not None:
            raw_max = run.params.get("max_images") if isinstance(run.params, dict) else None
            if isinstance(raw_max, int):
                run_max_images = raw_max
            existing_for_run = (
                session.scalar(
                    select(func.count())
                    .select_from(IdeaVisual)
                    .join(IdeaRevision, IdeaRevision.id == IdeaVisual.idea_revision_id)
                    .join(ProductIdea, ProductIdea.id == IdeaRevision.idea_id)
                    .where(ProductIdea.workflow_run_id == run.id)
                )
                or 0
            )

        provider_name = (
            "mock"
            if (
                (run is not None and run.provider_profile == ProviderProfile.MOCK)
                or self.settings.ai_image_provider == "mock"
                or self.settings.muse_provider == "mock"
            )
            else "muse"
        )

        generation_ids: list[UUID] = []
        for role in roles:
            idempotency_key = _sha256_hex([str(idea_revision_id), role.value, "attempt-1"])
            existing_gen = session.scalars(
                select(ImageGeneration).where(ImageGeneration.idempotency_key == idempotency_key)
            ).one_or_none()
            if existing_gen is not None:
                generation_ids.append(existing_gen.id)
                continue

            if existing_for_idea >= max_per_idea:
                continue
            if run_max_images is not None and existing_for_run >= run_max_images:
                continue

            prompt = build_visual_prompt(spec, role, blank=blank)
            reference_key: str | None = None
            reference_mime: str | None = None
            if role == VisualRole.PRODUCT_MOCKUP:
                reference_key, reference_mime = _concept_artwork_output_reference(
                    session, idea_revision_id
                )
                if reference_key is None:
                    reference_key, reference_mime = _authorized_blank_reference(
                        session, spec, blank
                    )
                # Ensure the key actually exists in ObjectStore before referencing it.
                if reference_key is not None and not self.store.exists(reference_key):
                    reference_key, reference_mime = None, None

            mode = "reference" if reference_key else "text"
            request_hash = _sha256_hex(
                {
                    "prompt": prompt,
                    "mode": mode,
                    "reference_key": reference_key,
                    "role": role.value,
                    "version": VISUAL_PROMPT_VERSION,
                }
            )
            gen_id = uuid4()
            session.execute(
                insert(ImageGeneration)
                .values(
                    id=gen_id,
                    provider=provider_name,
                    model=None,
                    request_hash=request_hash,
                    data_origin=data_origin,
                    prompt=prompt,
                    mode=mode,
                    reference_key=reference_key,
                    reference_mime=reference_mime,
                    repeat=1,
                    status="queued",
                    idempotency_key=idempotency_key,
                )
                .on_conflict_do_nothing(index_elements=[ImageGeneration.idempotency_key])
            )
            gen = session.scalars(
                select(ImageGeneration).where(ImageGeneration.idempotency_key == idempotency_key)
            ).one()
            session.execute(
                insert(IdeaVisual)
                .values(
                    id=uuid4(),
                    idea_revision_id=idea_revision_id,
                    role=role,
                    image_generation_id=gen.id,
                    qa=None,
                    qa_status="pending",
                    data_origin=data_origin,
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        IdeaVisual.idea_revision_id,
                        IdeaVisual.role,
                        IdeaVisual.image_generation_id,
                    ]
                )
            )
            generation_ids.append(gen.id)
            existing_for_idea += 1
            existing_for_run += 1

        session.flush()
        return generation_ids
