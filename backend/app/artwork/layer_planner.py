"""Budgeted Gemini planning over pinned, sanitized inputs; no image calls."""

import json
import math
from collections.abc import Callable
from typing import Any, TypeVar
from uuid import UUID

import structlog
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError, ReasoningProvider
from app.ai.budget import (
    compute_gemini_cost,
    estimate_gemini_cost,
    get_stage_budget,
    reconcile_reservation,
    reserve_budget,
    settle_failed_call,
)
from app.ai.json_repair import validate_structured
from app.ai.providers.mock import MockStructuredProvider
from app.ai.usage import record_usage_event
from app.artwork.character_graph import VERSION as CHARACTER_GRAPH_VERSION
from app.artwork.character_graph import arrange_layers
from app.artwork.contracts import (
    ArtworkPlanV1,
    Canvas,
    Framing,
    LayerPlanDraftV1,
    LayerSpecV1,
    LayerType,
    MockupSpecV1,
    NormBox,
    PrintSpecV1,
    PromptSetDraftV1,
    ReservedRegionV1,
    SupplierPinV1,
)
from app.artwork.fonts_registry import APPROVED_FONTS
from app.artwork.geometry_px import to_px, validate_boxes
from app.artwork.mock_fixtures import register_fixtures
from app.artwork.plan_review import VERSION as PLAN_REVIEW_VERSION
from app.artwork.plan_review import review_draft
from app.artwork.prompt_compiler import PROMPT_VERSION, canonical_hash
from app.artwork.prompts import layer_plan_v1, task_prompts_v1
from app.artwork.sanitize import clean_text, creative_context, source_denylist
from app.artwork.task_graph import (
    PROVIDER_CONFIG_REVISION,
    compile_task_graph,
    generation_keys,
    persist_task_graph,
)
from app.core.settings import Settings, ai_live_ready
from app.creative.context import CreativeContext, assemble
from app.models import (
    AnalysisInputManifest,
    ArtworkPlan,
    ArtworkTask,
    BlankRevision,
    IdeaReference,
    IdeaRevision,
    MarketProduct,
    PrintTemplate,
    ProductIdea,
    Source,
    SupplierBlank,
    WorkflowRun,
)
from app.schemas.ai import StructuredRequest, StructuredResult
from app.schemas.creative import ProductIdeaSpecV1
from app.schemas.enums import BlockerCode, DataOrigin, ProviderProfile, TemplateStatus
from app.schemas.suppliers import PrintRegionGeometryV1

T = TypeVar("T", bound=BaseModel)


class PlanningError(ValueError):
    def __init__(self, code: str, diagnostics: list[str] | None = None) -> None:
        self.code = code
        self.diagnostics = diagnostics or []
        super().__init__(code)


logger = structlog.get_logger()


def _contract_diagnostics(error: Exception) -> list[str]:
    """Rule names only (our validator text / error locations), never model input values."""
    if isinstance(error, PlanningError):
        return error.diagnostics
    if isinstance(error, ValidationError):
        return [
            "invalid_plan_contract:"
            + ".".join(str(p) for p in e["loc"])
            + ":"
            + str(e["msg"]).removeprefix("Value error, ")[:100]
            for e in error.errors()[:5]
        ]
    return ["invalid_plan_contract:" + str(error)[:100]]


def canvas_from_geometry(
    context: CreativeContext, blank: BlankRevision, template: PrintTemplate, settings: Settings
) -> tuple[Canvas, PrintSpecV1, PrintRegionGeometryV1]:
    if not template.geometry:
        raise PlanningError("BLOCKED_GEOMETRY", ["template_geometry_missing"])
    geometry = PrintRegionGeometryV1.model_validate(template.geometry)
    region = next((r for r in context.blank.print.regions if r.key == template.region_key), None)
    dpi = region.required_dpi if region else None
    width_mm = geometry.canvas_w if geometry.coordinate_system == "mm" else None
    height_mm = geometry.canvas_h if geometry.coordinate_system == "mm" else None
    if width_mm is None:
        dimensions = context.blank.dimensions_mm
        physical_width = dimensions.width or dimensions.diameter
        physical_height = dimensions.height or dimensions.diameter
        width_mm = float(physical_width) if physical_width is not None else None
        height_mm = float(physical_height) if physical_height is not None else None
    external = blank.external_ids
    # M4A has no px columns. Explicit pinned placeholder metadata is accepted;
    # otherwise physical template size + supplier DPI is the only valid derivation.
    width = external.get("canvas_width_px") or external.get("placeholder_width_px")
    height = external.get("canvas_height_px") or external.get("placeholder_height_px")
    if (
        width is None
        and height is None
        and external.get("connector") == "printify"
        and geometry.coordinate_system == "normalized_0_1"
        and geometry.canvas_w > 1
        and geometry.canvas_h > 1
    ):
        width, height = geometry.canvas_w, geometry.canvas_h
    if width is not None and height is not None:
        try:
            w, h = float(width), float(height)
            if not w.is_integer() or not h.is_integer() or not math.isfinite(w + h):
                raise ValueError
            width, height = int(w), int(h)
        except (ValueError, TypeError, OverflowError):
            raise PlanningError("BLOCKED_GEOMETRY", ["invalid_canvas_pixels"]) from None
    elif width_mm and height_mm and dpi:
        width, height = round(width_mm / 25.4 * dpi), round(height_mm / 25.4 * dpi)
    else:
        raise PlanningError("BLOCKED_GEOMETRY", ["canvas_pixels_or_physical_dpi_required"])
    if width < 1 or height < 1:
        raise PlanningError("BLOCKED_GEOMETRY", ["invalid_canvas_pixels"])
    limit = settings.artwork_max_canvas_px
    if max(width, height) > limit:
        # Supplier DPI is a minimum, not metadata that can be lowered to fit a cap.
        ratio = limit / max(width, height)
        scaled = (max(1, math.floor(width * ratio)), max(1, math.floor(height * ratio)))
        if (
            not width_mm
            or not height_mm
            or not dpi
            or min(scaled[0] / width_mm * 25.4, scaled[1] / height_mm * 25.4) < dpi * 0.99
        ):
            raise PlanningError("BLOCKED_GEOMETRY", ["canvas_limit_violates_supplier_dpi"])
        width, height = scaled
    verified = (
        blank.geometry_status == "verified"
        and template.status == TemplateStatus.VERIFIED
        and bool(geometry.safe)
    )
    return (
        Canvas(width=width, height=height),
        PrintSpecV1(
            width_mm=width_mm if verified else None,
            height_mm=height_mm if verified else None,
            dpi=dpi if verified else None,
            source="pinned_supplier_template",
        ),
        geometry,
    )


def _largest_template(session: Session, blank_revision_id: UUID) -> PrintTemplate | None:
    def area(item: PrintTemplate) -> float:
        geometry = item.geometry if isinstance(item.geometry, dict) else {}
        try:
            return float(geometry.get("canvas_w") or 0) * float(geometry.get("canvas_h") or 0)
        except (TypeError, ValueError):
            return 0.0

    templates = list(
        session.scalars(
            select(PrintTemplate)
            .where(PrintTemplate.blank_revision_id == blank_revision_id)
            .order_by(PrintTemplate.region_key)
        )
    )
    return max(templates, key=area, default=None)


def _darkest(palette: list[str]) -> str:
    """Darkest palette colour (readable text), or near-black."""

    def luma(hex_color: str) -> float:
        r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
        return 0.299 * r + 0.587 * g + 0.114 * b

    dark = min(palette, key=luma, default="#222222")
    return dark if luma(dark) < 110 else "#222222"


def build_plan(
    draft: LayerPlanDraftV1,
    *,
    idea_revision_id: UUID,
    blank: BlankRevision,
    template: PrintTemplate,
    match_id: UUID,
    canvas: Canvas,
    print_spec: PrintSpecV1,
    geometry: PrintRegionGeometryV1,
    model: str | None,
    audience: str = "",
) -> ArtworkPlanV1:
    layers: list[LayerSpecV1] = []
    regions: list[ReservedRegionV1] = []
    for order, item in enumerate(draft.layers, 1):
        if item.type == LayerType.TEXT:
            # Format fields the model sometimes omits: fill safe defaults, never block.
            item = item.model_copy(
                update={
                    "framing": Framing.BOX,
                    "box": item.box or NormBox(x=0.1, y=0.84, w=0.8, h=0.1),
                    "max_length": item.max_length or 24,
                    "color": item.color or _darkest(draft.art_direction.palette),
                }
            )
        data = item.model_dump(exclude={"prompt_intent"})
        data.update(
            order=order,
            box=to_px(item.box, canvas).model_dump()
            if item.box and item.framing == "box"
            else None,
        )
        if item.type == LayerType.CHOICE and data.get("options"):
            # Exactly one drawn master per choice layer: the first drawn option, the other
            # masters become generated variants (a mechanical fix, not a design choice).
            options = data["options"]
            first = next(
                (i for i, o in enumerate(options) if o.get("derivation") in {"master", "generate"}),
                0,
            )
            for i, option in enumerate(options):
                if i == first:
                    option["derivation"] = "master"
                elif option.get("derivation") == "master":
                    option["derivation"] = "generate"
        if item.type == LayerType.TEXT:
            data["font_id"] = next(iter(APPROVED_FONTS))
        if item.type == LayerType.PHOTO:
            data["mask_shape"] = (
                "ellipse"
                if (blank.shape or "").casefold() in {"circle", "round", "ellipse"}
                else "rounded_rect"
            )
            if data["mask_shape"] == "rounded_rect":
                data["corner_radius"] = max(1, round(min(canvas.width, canvas.height) * 0.02))
        layer = LayerSpecV1.model_validate(data)
        layers.append(layer)
        if item.type in (LayerType.PHOTO, LayerType.TEXT) and layer.box:
            regions.append(
                ReservedRegionV1(id=item.id + "-reserved", kind=item.type.value, box=layer.box)
            )
    layers = arrange_layers(layers, audience=audience)
    # Every plan: photos above drawn art (which leaves their slots empty), frames above
    # photos, real text on top; other layers keep the planned order.
    top = {"photo": 1, "frame_overlay": 2, "text": 3}
    layers = [
        layer.model_copy(update={"order": index})
        for index, layer in enumerate(
            sorted(
                layers,
                key=lambda layer: (
                    top.get(
                        "frame_overlay" if layer.role == "frame_overlay" else str(layer.type), 0
                    ),
                    layer.order,
                ),
            ),
            1,
        )
    ]
    errors = validate_boxes(layers, canvas, geometry)
    if (
        blank.product_type
        and "ornament" in blank.product_type.casefold()
        and not any(layer.role == "base_character" for layer in layers)
    ):
        by_id = {layer.id: layer for layer in layers}
        background = by_id.get("background")
        if (
            not background
            or background.type != LayerType.CHOICE
            or background.framing != "canvas"
            or len(background.options) != 4
            or sorted(o.derivation for o in background.options)
            != ["master", "recolor", "recolor", "recolor"]
        ):
            errors.append("ornament:background_requires_four_master_recolors")
        if not any(layer.type == LayerType.PHOTO for layer in layers):
            errors.append("ornament:photo_required")
        for key in ("name", "year"):
            if key not in by_id or by_id[key].type != LayerType.TEXT:
                errors.append(f"ornament:{key}_text_required")
        photos = [layer.order for layer in layers if layer.type == LayerType.PHOTO]
        if any(
            layer.role == "frame_overlay" and photos and layer.order < max(photos)
            for layer in layers
        ):
            errors.append("ornament:frame_must_be_above_photo")
    if errors:
        raise PlanningError("invalid_layer_geometry", errors)
    verified = (
        blank.geometry_status == "verified"
        and template.status == TemplateStatus.VERIFIED
        and bool(geometry.safe)
    )
    return ArtworkPlanV1(
        idea_revision_id=idea_revision_id,
        supplier=SupplierPinV1(
            blank_revision_id=blank.id,
            print_template_id=template.id,
            supplier_match_id=match_id,
            external_ids={k: str(v) for k, v in blank.external_ids.items()},
            product_url=blank.product_url,
            url_kind=blank.url_kind,
            geometry_status=blank.geometry_status,
        ),
        canvas=canvas,
        print=print_spec,
        art_direction=draft.art_direction,
        layers=layers,
        reserved_regions=regions,
        mockup=MockupSpecV1(strategy="flat_artwork_only"),
        package_grade="production" if verified else "draft",
        blockers=[] if verified else [BlockerCode.BLOCKED_GEOMETRY],
        prompt_version=layer_plan_v1.VERSION,
        planner_model=model,
    )


def _safe_data(value: Any, denylist: set[str]) -> Any:
    if isinstance(value, str):
        return clean_text(value, denylist)
    if isinstance(value, list):
        return [_safe_data(item, denylist) for item in value]
    if isinstance(value, dict):
        return {
            key: _safe_data(item, denylist)
            for key, item in value.items()
            if key
            not in {
                "market_reference_ids",
                "evidence_refs",
                "blank_revision_id",
                "template_revision_id",
            }
        }
    return value


def _validate_model_text(value: Any, denylist: set[str]) -> None:
    if isinstance(value, str) and value and not clean_text(value, denylist):
        raise PlanningError("unsafe_model_plan")
    if isinstance(value, list):
        for item in value:
            _validate_model_text(item, denylist)
    if isinstance(value, dict):
        for item in value.values():
            _validate_model_text(item, denylist)


async def plan_artwork(
    sessions: Callable[[], Session],
    settings: Settings,
    *,
    idea_revision_id: UUID,
    run_id: UUID | None,
    reasoning: ReasoningProvider,
) -> UUID:
    with sessions() as session:
        revision = session.get(IdeaRevision, idea_revision_id)
        if revision is None:
            raise PlanningError("idea_revision_missing")
        spec = ProductIdeaSpecV1.model_validate(revision.spec)
        ref = session.scalar(
            select(IdeaReference)
            .where(IdeaReference.idea_revision_id == revision.id)
            .order_by(IdeaReference.manifest_id)
        )
        if ref is None or ref.match_id is None:
            raise PlanningError("pinned_match_missing")
        context = assemble(session, ref.manifest_id, ref.match_id)
        if (
            revision.blank_revision_id != context.blank_revision_id
            or spec.blank_revision_id != context.blank_revision_id
        ):
            raise PlanningError("pinned_blank_mismatch")
        blank = session.get(BlankRevision, context.blank_revision_id)
        assert blank is not None
        identity = session.get(SupplierBlank, blank.blank_id)
        if identity is None or identity.supplier_id != context.blank.supplier_id:
            raise PlanningError("pinned_supplier_mismatch")
        idea = session.get(ProductIdea, revision.idea_id)
        run = session.get(WorkflowRun, run_id) if run_id else None
        if (
            idea is None
            or idea.data_origin != context.data_origin
            or (run_id and (run is None or run.data_origin != context.data_origin))
        ):
            raise PlanningError("run_origin_mismatch")
        template = session.scalar(
            select(PrintTemplate).where(
                PrintTemplate.blank_revision_id == blank.id,
                PrintTemplate.region_key == spec.layout.print_region,
            )
        )
        if template is None and not spec.layout.template_revision_id:
            # The idea named a region this blank does not have (e.g. "all-over-print" on
            # trunks with leg panels): use the blank's largest real print area instead.
            template = _largest_template(session, blank.id)
        if template is None or (
            spec.layout.template_revision_id and template.id != spec.layout.template_revision_id
        ):
            raise PlanningError("pinned_template_mismatch")
        manifest = session.get(AnalysisInputManifest, ref.manifest_id)
        product = session.get(MarketProduct, manifest.product_id) if manifest else None
        source = session.get(Source, product.source_id) if product else None
        sources = (
            [
                {
                    "domain": source.domain,
                    "name": product.title or "",
                    **{
                        key: source.config[key]
                        for key in ("brand", "competitor")
                        if isinstance(source.config, dict) and key in source.config
                    },
                }
            ]
            if source and product
            else []
        )
        denylist = source_denylist(sources)
        safe_idea = _safe_data(spec.model_dump(mode="json"), denylist)
        mechanism = context.features.personalization_profile or layer_plan_v1.fallback_profile(
            context.source_personalization
        )
        modules = layer_plan_v1.modules_for(mechanism)
        input_hash = canonical_hash(
            {
                "idea": spec.model_dump(mode="json"),
                "profile": mechanism.model_dump(mode="json"),
                "modules": modules,
                "blank": blank.spec,
                "external": blank.external_ids,
                "geometry_status": blank.geometry_status,
                "template": template.geometry,
                "template_id": str(template.id),
                "template_status": template.status.value,
                "supplier_url": blank.product_url,
                "supplier_url_kind": blank.url_kind,
                "match_id": str(context.match_id),
                "prompt": layer_plan_v1.VERSION,
                "task_prompt": task_prompts_v1.VERSION,
                "compiler_prompt": PROMPT_VERSION,
                "character_graph": CHARACTER_GRAPH_VERSION,
                "plan_review": PLAN_REVIEW_VERSION,
                "provider_config_revision": PROVIDER_CONFIG_REVISION,
                "model": settings.ai_reasoning_model,
                "limit": settings.artwork_max_canvas_px,
            }
        )
        prior = session.scalar(
            select(ArtworkPlan)
            .join(ArtworkTask, ArtworkTask.plan_id == ArtworkPlan.id)
            .where(
                ArtworkPlan.idea_revision_id == idea_revision_id,
                ArtworkTask.task_key == "mockup-base",
                ArtworkTask.spec["params"]["planning_input_hash"].astext == input_hash,
            )
            .order_by(ArtworkPlan.revision.desc())
        )
        if prior:
            return prior.id
        # A blocked plan is never a cache hit: model output varies, so a retry re-plans.
        preplan_error: PlanningError | None = None
        try:
            canvas, print_spec, geometry = canvas_from_geometry(context, blank, template, settings)
        except PlanningError as error:
            preplan_error = error
        # Detach all pinned ORM inputs; no database transaction spans model calls.
        session.expunge(blank)
        session.expunge(template)
    if preplan_error:
        return _persist_blocked(
            sessions, idea_revision_id, blank.id, run_id, input_hash, preplan_error.diagnostics
        )
    profile = (
        ProviderProfile.MOCK
        if isinstance(reasoning, MockStructuredProvider)
        else ProviderProfile.CONFIGURED
    )
    if profile == ProviderProfile.CONFIGURED:
        ready, reasons = ai_live_ready(settings)
        if context.data_origin == DataOrigin.FIXTURE or not ready:
            raise AIProviderError(
                "disabled", diagnostics=reasons or ["fixture_configured_forbidden"]
            )
    elif context.data_origin != DataOrigin.FIXTURE:
        raise AIProviderError("disabled", diagnostics=["mock_planning_requires_fixture_origin"])
    if isinstance(reasoning, MockStructuredProvider):
        register_fixtures(reasoning)
    calls = 0
    repairs: set[str] = set()

    async def call(request: StructuredRequest) -> StructuredResult:
        nonlocal calls
        stage = get_stage_budget()
        with sessions() as session, session.begin():
            reservation_id = (
                stage.reservation_id
                if stage and calls == 0
                else reserve_budget(
                    session,
                    settings=settings,
                    profile=profile,
                    amount_usd=estimate_gemini_cost(settings, profile),
                    workflow_run_id=run_id,
                ).id
            )
        calls += 1
        try:
            result = await reasoning.generate(request)
        except Exception as exc:
            with sessions() as session, session.begin():
                settle_failed_call(session, reservation_id, exc, profile=profile)
            raise
        cost, status = compute_gemini_cost(settings, result.usage, profile)
        with sessions() as session, session.begin():
            reconcile_reservation(session, reservation_id, actual_usd=cost)
            record_usage_event(
                session,
                operation="artwork.plan",
                provider=result.provider,
                model=result.model,
                data_origin=context.data_origin,
                cost_status=status,
                cost_usd=cost,
                usage=result.usage,
                workflow_run_id=run_id,
                entity_id=idea_revision_id,
            )
        return result

    async def structured(model: type[T], system: str, data: dict[str, Any]) -> tuple[T, str | None]:
        schema = model.model_json_schema()
        if model is PromptSetDraftV1:
            schema["x-task-keys"] = data["task_keys"]
        request = StructuredRequest(
            system_instruction=system,
            untrusted_data_blocks=[json.dumps(data)],
            response_json_schema=schema,
            max_output_tokens=10000,
        )
        result = await call(request)

        async def repair(raw: str, errors: list[str]) -> str:
            repairs.add(model.__name__)
            repaired = await call(
                request.model_copy(
                    update={
                        "system_instruction": system
                        + "\nRepair schema errors: "
                        + json.dumps([error.rsplit(":", 1)[-1] for error in errors])
                    }
                )
            )
            return repaired.raw_text

        return await validate_structured(
            result.raw_text, model, repair=repair if model.__name__ not in repairs else None
        ), result.model

    data = {
        "idea": safe_idea,
        "market": creative_context(
            {
                "niche": context.features.niche,
                "recipient": context.features.recipients,
                "occasion": context.features.occasions,
                "emotion": context.features.emotional_value,
                "personalization_mechanism": context.features.personalization_mechanisms,
                # How the source composes its art (described, never copied).
                "source_art_style": context.features.art_style,
                "source_layout": context.features.layout,
                "product_type": blank.product_type,
                "technique": context.blank.print.technology,
            },
            sources=sources,
        ),
        "source_personalization": [
            _safe_data(f.model_dump(mode="json"), denylist) for f in context.source_personalization
        ],
        "canvas_aspect": canvas.width / canvas.height,
        "safe_geometry": geometry.model_dump(mode="json"),
        "product_type": clean_text(blank.product_type or "unknown", denylist),
        "personalization_profile": _safe_data(mechanism.model_dump(mode="json"), denylist),
    }
    draft, model_id = await structured(LayerPlanDraftV1, layer_plan_v1.compose(modules), data)
    _validate_model_text(draft.model_dump(mode="json"), denylist)
    try:
        plan = build_plan(
            draft,
            idea_revision_id=idea_revision_id,
            blank=blank,
            template=template,
            match_id=context.match_id,
            canvas=canvas,
            print_spec=print_spec,
            geometry=geometry,
            model=model_id,
            audience=f"{spec.target.recipient} {spec.title_en}",
        )
    except (PlanningError, ValueError) as error:
        # One semantic repair only. Do not echo hostile model prose back to the model.
        diagnostics = _contract_diagnostics(error)
        if "LayerPlanDraftV1" in repairs:
            return _persist_blocked(
                sessions, idea_revision_id, blank.id, run_id, input_hash, diagnostics
            )
        repairs.add("LayerPlanDraftV1")
        draft, model_id = await structured(
            LayerPlanDraftV1,
            layer_plan_v1.compose(modules) + "\nCorrect geometry: " + json.dumps(diagnostics),
            data,
        )
        _validate_model_text(draft.model_dump(mode="json"), denylist)
        try:
            plan = build_plan(
                draft,
                idea_revision_id=idea_revision_id,
                blank=blank,
                template=template,
                match_id=context.match_id,
                canvas=canvas,
                print_spec=print_spec,
                geometry=geometry,
                model=model_id,
                audience=f"{spec.target.recipient} {spec.title_en}",
            )
        except (PlanningError, ValueError) as final:
            diagnostics = _contract_diagnostics(final)
            return _persist_blocked(
                sessions, idea_revision_id, blank.id, run_id, input_hash, diagnostics
            )
    # Quality review against the source structure: Gemini repairs its own plan once.
    issues = review_draft(draft, context.source_personalization, modules, mechanism.max_subjects)
    if issues:
        logger.info("layer_plan_review", issues=issues, idea_revision_id=str(idea_revision_id))
        try:
            revised, revised_model = await structured(
                LayerPlanDraftV1,
                layer_plan_v1.compose(modules)
                + "\nYour previous plan broke these rules; return a corrected full plan: "
                + json.dumps(issues),
                data,
            )
            _validate_model_text(revised.model_dump(mode="json"), denylist)
            remaining = review_draft(
                revised, context.source_personalization, modules, mechanism.max_subjects
            )
            if len(remaining) < len(issues):
                plan = build_plan(
                    revised,
                    idea_revision_id=idea_revision_id,
                    blank=blank,
                    template=template,
                    match_id=context.match_id,
                    canvas=canvas,
                    print_spec=print_spec,
                    geometry=geometry,
                    model=revised_model,
                    audience=f"{spec.target.recipient} {spec.title_en}",
                )
                draft, model_id = revised, revised_model
            logger.info("layer_plan_review_result", remaining=remaining)
        except (PlanningError, ValueError, AIProviderError) as error:
            # Keep the first valid plan; the review is advisory.
            logger.info("layer_plan_review_skipped", reason=type(error).__name__)
    for value in [
        plan.art_direction.style,
        plan.art_direction.lighting,
        *plan.art_direction.motifs,
        *(layer.label for layer in plan.layers),
    ]:
        if value and not clean_text(value, denylist):
            raise PlanningError("unsafe_model_plan")
    keys = generation_keys(plan)
    if isinstance(reasoning, MockStructuredProvider):
        register_fixtures(reasoning, keys)
    prompts, _ = await structured(
        PromptSetDraftV1,
        task_prompts_v1.SYSTEM,
        {
            "art_direction": plan.art_direction.model_dump(mode="json"),
            "task_keys": keys,
            "layers": _safe_data(
                [layer.model_dump(mode="json") for layer in draft.layers], denylist
            ),
            "reserved_regions": [
                region.model_dump(mode="json") for region in plan.reserved_regions
            ],
        },
    )
    for prompt in prompts.prompts:
        if any(
            not clean_text(value, denylist)
            for value in [prompt.prompt, *prompt.negative_constraints, *prompt.qa_expectations]
            if value
        ):
            raise PlanningError("unsafe_model_prompt")
    graph = compile_task_graph(plan, prompts)
    for task in graph.tasks:
        if task.task_key == "mockup-base":
            task.params.update(
                planning_input_hash=input_hash,
                planner_schema="LayerPlanDraftV1",
                planner_prompt=layer_plan_v1.VERSION,
                task_prompt=task_prompts_v1.VERSION,
                planner_model=model_id,
            )
    with sessions() as session, session.begin():
        _lock(session, idea_revision_id)
        # Recheck approval and origin after the model call, as in CreativeService.
        fresh_context = assemble(session, context.manifest_id, context.match_id)
        if fresh_context.blank_revision_id != blank.id:
            raise PlanningError("planning_input_changed")
        fresh = session.get(IdeaRevision, idea_revision_id)
        fresh_blank = session.get(BlankRevision, blank.id)
        fresh_template = session.get(PrintTemplate, template.id)
        if (
            fresh is None
            or fresh.spec != spec.model_dump(mode="json")
            or fresh_blank is None
            or fresh_blank.spec != blank.spec
            or fresh_blank.external_ids != blank.external_ids
            or fresh_blank.geometry_status != blank.geometry_status
            or fresh_template is None
            or fresh_template.geometry != template.geometry
            or fresh_template.status != template.status
        ):
            raise PlanningError("planning_input_changed")
        plan_hash = graph.plan_hash
        row = session.scalar(
            select(ArtworkPlan).where(
                ArtworkPlan.idea_revision_id == idea_revision_id, ArtworkPlan.plan_hash == plan_hash
            )
        )
        if row is None:
            row = ArtworkPlan(
                idea_revision_id=idea_revision_id,
                blank_revision_id=blank.id,
                revision=_next_revision(session, idea_revision_id),
                plan=plan.model_dump(mode="json"),
                plan_hash=plan_hash,
                status="executable",
                blockers=[b.value for b in plan.blockers],
                workflow_run_id=run_id,
            )
            session.add(row)
            session.flush()
        else:
            # A concurrent planner already committed the same plan. Keep its
            # immutable prompts and graph rather than replacing its requests.
            return row.id
        persist_task_graph(session, row.id, graph)
        return row.id


def _lock(session: Session, idea_revision_id: UUID) -> None:
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
        {"key": "artwork-plan:" + str(idea_revision_id)},
    )


def _next_revision(session: Session, idea_revision_id: UUID) -> int:
    return (
        int(
            session.scalar(
                select(func.max(ArtworkPlan.revision)).where(
                    ArtworkPlan.idea_revision_id == idea_revision_id
                )
            )
            or 0
        )
        + 1
    )


def _persist_blocked(
    sessions: Callable[[], Session],
    idea_revision_id: UUID,
    blank_id: UUID,
    run_id: UUID | None,
    input_hash: str,
    diagnostics: list[str],
) -> UUID:
    payload = {
        "schema_version": "artwork-plan.v1",
        "planning_input_hash": input_hash,
        "diagnostics": diagnostics,
        "executable": False,
    }
    digest = canonical_hash(payload)
    with sessions() as session, session.begin():
        _lock(session, idea_revision_id)
        row = session.scalar(
            select(ArtworkPlan).where(
                ArtworkPlan.idea_revision_id == idea_revision_id, ArtworkPlan.plan_hash == digest
            )
        )
        if row is None:
            row = ArtworkPlan(
                idea_revision_id=idea_revision_id,
                blank_revision_id=blank_id,
                revision=_next_revision(session, idea_revision_id),
                plan=payload,
                plan_hash=digest,
                status="blocked",
                blockers=[BlockerCode.BLOCKED_GEOMETRY.value],
                workflow_run_id=run_id,
            )
            session.add(row)
            session.flush()
        return row.id
