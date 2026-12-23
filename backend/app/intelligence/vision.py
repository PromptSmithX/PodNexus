"""Claim/commit, resolve stored bytes, then call vision outside all transactions."""

import hashlib
import io
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from PIL import Image, UnidentifiedImageError
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError, VisionProvider
from app.ai.budget import (
    compute_gemini_cost,
    estimate_gemini_cost,
    get_stage_budget,
    reconcile_reservation,
    reserve_budget,
    settle_failed_call,
)
from app.ai.json_repair import validate_structured
from app.ai.providers.gemini import GeminiProvider
from app.ai.providers.mock import MockStructuredProvider
from app.core.settings import ai_live_ready, get_settings
from app.intelligence.manifests import canonical, image_allowed, load_bundle, store_factory
from app.intelligence.mock_fixtures import with_fixtures
from app.intelligence.prompts import vision_v1 as prompt
from app.models import (
    AIUsageEvent,
    AnalysisInputManifest,
    MarketProduct,
    ProductAnalysis,
    ProductImage,
    Source,
    utcnow,
)
from app.schemas.ai import ProviderImage, StructuredResult, VisionRequest
from app.schemas.enums import (
    AnalysisStatus,
    CostStatus,
    DataOrigin,
    ObservationBasis,
    ProviderProfile,
)
from app.schemas.intelligence import AnalysisInputManifestV1, ManifestImageV1, ProductAnalysisV1
from app.storage import ObjectStore


def provider_identity(vision: VisionProvider) -> tuple[str, str | None]:
    if isinstance(vision, MockStructuredProvider):
        return "mock", None
    return (
        "gemini"
        if isinstance(vision, GeminiProvider)
        else str(getattr(vision, "provider", type(vision).__name__)),
        getattr(vision, "model", None),
    )


def cache_key(row: AnalysisInputManifest, provider: str, model: str | None) -> str:
    settings = get_settings()
    return hashlib.sha256(
        canonical(
            {
                "input_hash": row.input_hash,
                "provider": provider,
                "model": model,
                "prompt_version": prompt.PROMPT_VERSION,
                "schema_version": "1.0",
                "schema": ProductAnalysisV1.model_json_schema(),
                "system": prompt.SYSTEM_INSTRUCTION,
                "max_tokens": prompt.MAX_OUTPUT_TOKENS,
                "timeout": settings.ai_request_timeout_seconds,
                "input_price": settings.ai_gemini_price_input_per_mtok_usd,
                "output_price": settings.ai_gemini_price_output_per_mtok_usd,
            }
        )
    ).hexdigest()


def enqueue_analysis(session: Session, manifest_id: UUID, provider: str, model: str | None) -> UUID:
    manifest = session.get(AnalysisInputManifest, manifest_id)
    if manifest is None:
        raise LookupError("manifest_not_found")
    key = cache_key(manifest, provider, model)
    session.execute(
        insert(ProductAnalysis)
        .values(
            id=uuid4(),
            manifest_id=manifest_id,
            cache_key=key,
            provider=provider,
            model=model,
            prompt_version=prompt.PROMPT_VERSION,
            schema_version="1.0",
            status=AnalysisStatus.QUEUED,
            cost_status=CostStatus.UNKNOWN,
            data_origin=manifest.data_origin,
        )
        .on_conflict_do_nothing(index_elements=["cache_key"])
    )
    identity = session.scalar(select(ProductAnalysis.id).where(ProductAnalysis.cache_key == key))
    assert identity is not None
    return identity


def check_result(
    result: ProductAnalysisV1,
    manifest: AnalysisInputManifestV1,
    manifest_id: UUID,
    bundle: dict[str, Any],
) -> ProductAnalysisV1:
    if result.product_id != manifest.product_id or result.input_manifest_id != manifest_id:
        raise AIProviderError("invalid_output", diagnostics=["foreign_entity_reference"])
    if result.prompt_version != prompt.PROMPT_VERSION:
        raise AIProviderError("invalid_output", diagnostics=["prompt_version_mismatch"])
    # Owner decision 2026-12-10: drop unknown references (e.g. an image id cited as evidence)
    # instead of discarding the whole analysis; only manifest evidence ids are ever kept.
    allowed = set(manifest.evidence_ids)
    kept = [ref for ref in result.evidence_refs if ref in allowed]
    result = result.model_copy(update={"evidence_refs": kept or list(manifest.evidence_ids)[:5]})
    hypotheses = []
    for hypothesis in result.physical_hypotheses:
        hypothesis = hypothesis.model_copy(
            update={"evidence_refs": [r for r in hypothesis.evidence_refs if r in allowed]}
        )
        observed = bundle["observed"].get(hypothesis.field)
        if observed is not None and bundle["observed_basis"].get(hypothesis.field) in {
            None,
            "observed",
        }:
            try:
                same = Decimal(str(observed)) == Decimal(str(hypothesis.value))
            except Exception:
                same = observed == hypothesis.value
            if not same:
                hypothesis = hypothesis.model_copy(update={"basis": ObservationBasis.CONFLICT})
        # AI cannot elevate a property to observed or human_verified.
        if hypothesis.basis in {ObservationBasis.OBSERVED, ObservationBasis.HUMAN_VERIFIED}:
            hypothesis = hypothesis.model_copy(update={"basis": ObservationBasis.INFERRED})
        hypotheses.append(hypothesis)
    return result.model_copy(update={"physical_hypotheses": hypotheses})


def analysis_image(raw: bytes) -> ProviderImage:
    if len(raw) > get_settings().crawl_max_image_bytes:
        raise ValueError("image_too_large")
    with Image.open(io.BytesIO(raw)) as image:
        if image.width * image.height > 25_000_000:
            raise ValueError("image_too_large")
        image.load()
        copy = image.copy()
    copy.thumbnail((1024, 1024))
    if copy.mode not in {"RGB", "RGBA"}:
        copy = copy.convert("RGB")
    buffer = io.BytesIO()
    copy.save(buffer, "PNG")
    return ProviderImage(data=buffer.getvalue(), mime="image/png")


@dataclass(frozen=True)
class AnalysisImageRef:
    item: ManifestImageV1
    storage_key: str
    digest: str | None


def select_analysis_images(
    session: Session,
    row: AnalysisInputManifest,
    source: Source,
    manifest: AnalysisInputManifestV1 | None = None,
) -> list[AnalysisImageRef]:
    """Pinned manifest images that policy still allows; DB reads only, no object-store I/O."""
    manifest = manifest or AnalysisInputManifestV1.model_validate(row.manifest)
    refs = []
    for item in manifest.images:
        image = session.get(ProductImage, item.image_id)
        if (
            image is not None
            and image_allowed(image, source, row.data_origin)
            and image.storage_key
            and hashlib.sha256(image.storage_key.encode()).hexdigest() == item.content_key_hash
        ):
            refs.append(AnalysisImageRef(item, image.storage_key, image.sha256))
    return refs


def load_analysis_images(
    store: ObjectStore, refs: list[AnalysisImageRef]
) -> tuple[list[tuple[AnalysisImageRef, ProviderImage]], bool]:
    """Read, hash-check and resize the images. Returns (loaded, any_missing_or_invalid)."""
    loaded: list[tuple[AnalysisImageRef, ProviderImage]] = []
    missing = False
    for ref in refs:
        try:
            raw = store.get(ref.storage_key)
            if ref.digest and hashlib.sha256(raw).hexdigest() != ref.digest:
                raise ValueError("image_hash_mismatch")
            loaded.append((ref, analysis_image(raw)))
        except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
            missing = True
    return loaded, missing


async def analyze(
    sessions: Callable[[], Session],
    manifest_id: UUID,
    vision: VisionProvider,
    *,
    store: ObjectStore | None = None,
) -> UUID:
    provider, model = provider_identity(vision)
    with sessions() as session:
        identity = enqueue_analysis(session, manifest_id, provider, model)
        # A failed analysis is never a cache hit: retry it with a fresh provider call.
        session.execute(
            update(ProductAnalysis)
            .where(
                ProductAnalysis.id == identity,
                ProductAnalysis.status.in_((AnalysisStatus.FAILED, AnalysisStatus.INVALID)),
            )
            .values(status=AnalysisStatus.QUEUED, error=None)
        )
        claimed = session.execute(
            update(ProductAnalysis)
            .where(ProductAnalysis.id == identity, ProductAnalysis.status == AnalysisStatus.QUEUED)
            .values(status=AnalysisStatus.RUNNING)
            .returning(ProductAnalysis.id)
        ).scalar_one_or_none()
        session.commit()
        if claimed is None:
            return identity
        row = session.get(AnalysisInputManifest, manifest_id)
        assert row is not None
        manifest = AnalysisInputManifestV1.model_validate(row.manifest)
        input_hash = row.input_hash
        # Capture DB metadata before closing. No object-store or provider I/O here.
        source = session.get(Source, session.get(MarketProduct, row.product_id).source_id)  # type: ignore[union-attr]
        assert source is not None
        refs = select_analysis_images(session, row, source, manifest)
        session.expunge(row)
    store = store or store_factory()
    calls: list[tuple[UUID, StructuredResult | None]] = []
    started = time.monotonic()
    result = None
    error: dict[str, Any] | None = None
    final_status = AnalysisStatus.SUCCEEDED
    try:
        bundle = load_bundle(row, store)
        loaded, missing = load_analysis_images(store, refs)
        images = [image for _, image in loaded]
        if type(vision) is MockStructuredProvider:
            vision = with_fixtures(vision, bundle, manifest_id)
        request = VisionRequest(
            system_instruction=prompt.SYSTEM_INSTRUCTION,
            untrusted_data_blocks=[
                json.dumps(
                    {
                        "input_manifest_id": str(manifest_id),
                        "prompt_version": prompt.PROMPT_VERSION,
                        "input_hash": input_hash,
                        "input": bundle,
                        "image_diagnostic": "missing_image" if missing or not images else None,
                    },
                    default=str,
                )
            ],
            response_json_schema=ProductAnalysisV1.model_json_schema(),
            max_output_tokens=prompt.MAX_OUTPUT_TOKENS,
            images=images,
        )

        profile = ProviderProfile.CONFIGURED if provider == "gemini" else ProviderProfile.MOCK

        async def call(call_request: VisionRequest) -> StructuredResult:
            usage_id = uuid4()
            settings = get_settings()
            if profile == ProviderProfile.CONFIGURED:
                ready, reasons = ai_live_ready(settings)
                if not ready or manifest.data_origin == DataOrigin.FIXTURE:
                    raise AIProviderError(
                        "disabled", diagnostics=reasons or ["fixture_configured_forbidden"]
                    )
            stage_ctx = get_stage_budget()
            use_stage_reservation = stage_ctx is not None and len(calls) == 0
            with sessions() as session, session.begin():
                if use_stage_reservation:
                    assert stage_ctx is not None
                    reservation_id = stage_ctx.reservation_id
                else:
                    est = estimate_gemini_cost(settings, profile)
                    reservation = reserve_budget(
                        session,
                        settings=settings,
                        profile=profile,
                        amount_usd=est,
                        workflow_run_id=stage_ctx.workflow_run_id if stage_ctx else None,
                    )
                    reservation_id = reservation.id
                session.add(
                    AIUsageEvent(
                        id=usage_id,
                        operation="vision",
                        entity_id=identity,
                        provider=provider,
                        model=model,
                        images=len(call_request.images),
                        data_origin=manifest.data_origin,
                        workflow_run_id=stage_ctx.workflow_run_id if stage_ctx else None,
                        stage_job_id=stage_ctx.stage_job_id if stage_ctx else None,
                        cost_status=CostStatus.UNKNOWN,
                    )
                )
            calls.append((usage_id, None))
            try:
                response = await vision.analyze(call_request)
            except AIProviderError as exc:
                with sessions() as session, session.begin():
                    settle_failed_call(session, reservation_id, exc, profile=profile)
                raise
            except Exception as exc:
                with sessions() as session, session.begin():
                    settle_failed_call(session, reservation_id, exc, profile=profile)
                raise
            cost_usd, _ = compute_gemini_cost(settings, response.usage, profile)
            with sessions() as session, session.begin():
                reconcile_reservation(session, reservation_id, actual_usd=cost_usd)
            calls[-1] = (usage_id, response)
            return response

        async def repair(raw: str, diagnostics: list[str]) -> str:
            repaired = await call(
                request.model_copy(
                    update={
                        "untrusted_data_blocks": request.untrusted_data_blocks
                        + [
                            json.dumps(
                                {"invalid_output": raw, "validation_diagnostics": diagnostics}
                            )
                        ]
                    }
                )
            )
            return repaired.raw_text

        try:
            response = await call(request)
            raw_text = response.raw_text
        except AIProviderError as exc:
            if exc.code != "invalid_output":
                raise
            # Gemini's transport rejects non-JSON before returning its raw body.
            # Make the single repair request from the pinned input in that case.
            raw_text = ""

        def pin(raw: str) -> str:
            # Server-owned identity fields: set them ourselves instead of trusting the model.
            try:
                value = json.loads(raw)
            except ValueError:
                return raw
            if not isinstance(value, dict):
                return raw
            value.update(
                schema_version="1.0",
                prompt_version=prompt.PROMPT_VERSION,
                product_id=str(manifest.product_id),
                input_manifest_id=str(manifest_id),
            )
            return json.dumps(value)

        async def pinned_repair(raw: str, diagnostics: list[str]) -> str:
            return pin(await repair(raw, diagnostics))

        validated = await validate_structured(
            pin(raw_text), ProductAnalysisV1, repair=pinned_repair
        )
        result = check_result(validated, manifest, manifest_id, bundle)
        if missing or not images:
            result = result.model_copy(
                update={
                    "uncertainties": result.uncertainties
                    + ["missing_image: image-dependent properties remain unverified"]
                }
            )
    except AIProviderError as exc:
        final_status = (
            AnalysisStatus.INVALID if exc.code == "invalid_output" else AnalysisStatus.FAILED
        )
        error = {"code": exc.code, "diagnostics": exc.diagnostics, "retryable": exc.retryable}
    except Exception:
        final_status = AnalysisStatus.FAILED
        error = {"code": "input_unavailable"}
    settings = get_settings()
    total_cost: Decimal | None = None
    usage_input: int | None = None
    usage_output: int | None = None
    with sessions() as session:
        for usage_id, call_response in calls:
            usage_row = session.get(AIUsageEvent, usage_id)
            assert usage_row is not None
            if call_response is not None:
                usage_row.input_tokens = call_response.usage.input_tokens
                usage_row.output_tokens = call_response.usage.output_tokens
                if call_response.usage.input_tokens is not None:
                    usage_input = (usage_input or 0) + call_response.usage.input_tokens
                if call_response.usage.output_tokens is not None:
                    usage_output = (usage_output or 0) + call_response.usage.output_tokens
                call_cost, call_cost_status = compute_gemini_cost(
                    settings, call_response.usage, profile
                )
                usage_row.cost_usd = call_cost
                usage_row.cost_status = call_cost_status
        events = [session.get(AIUsageEvent, usage_id) for usage_id, _ in calls]
        if events and all(event is not None and event.cost_usd is not None for event in events):
            total_cost = sum(
                (event.cost_usd for event in events if event and event.cost_usd is not None),
                Decimal(0),
            )
        final_cost_status = (
            CostStatus.ACTUAL
            if profile == ProviderProfile.MOCK and total_cost is not None
            else CostStatus.ESTIMATED
            if total_cost is not None
            else CostStatus.UNKNOWN
        )
        session.execute(
            update(ProductAnalysis)
            .where(ProductAnalysis.id == identity, ProductAnalysis.status == AnalysisStatus.RUNNING)
            .values(
                status=final_status,
                result=result.model_dump(mode="json") if result else None,
                error=error,
                usage={"input_tokens": usage_input, "output_tokens": usage_output},
                latency_ms=int((time.monotonic() - started) * 1000),
                cost_usd=total_cost,
                cost_status=final_cost_status,
                finished_at=utcnow(),
            )
        )
        session.commit()
    return identity
