"""Budgeted Gemini planning over pinned, sanitized inputs; no image calls."""

import json
import math
from collections.abc import Awaitable, Callable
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
from app.artwork import separation, task_graph
from app.artwork.character_graph import VERSION as CHARACTER_GRAPH_VERSION
from app.artwork.character_graph import arrange_layers, base_notes
from app.artwork.contracts import (
    ArtworkPlanV1,
    Canvas,
    DraftLayerV1,
    Framing,
    LayerPlanDraftV1,
    LayerSpecV1,
    LayerType,
    MemberGroupDraftV1,
    MockupSpecV1,
    NormBox,
    OptionReplacementsV1,
    OptionReviewV1,
    PrintSpecV1,
    ProductMockupSpecV1,
    ProductMockupSurveyV1,
    PromptReviewV1,
    PromptSetDraftV1,
    ReservedRegionV1,
    SupplierPinV1,
)
from app.artwork.fonts_registry import APPROVED_FONTS, font_catalogue
from app.artwork.geometry_px import to_px, validate_boxes
from app.artwork.member_planning import plan_members
from app.artwork.mock_fixtures import register_fixtures
from app.artwork.option_review import apply_replacements, review_options, revise_payload
from app.artwork.plan_repair import repair_draft
from app.artwork.plan_review import VERSION as PLAN_REVIEW_VERSION
from app.artwork.plan_review import review_draft
from app.artwork.prompt_compiler import PROMPT_VERSION, canonical_hash
from app.artwork.prompt_review import review_prompt_set
from app.artwork.prompts import (
    layer_plan_v1,
    mockup_spec_v1,
    option_review_v1,
    prompt_review_v1,
    task_prompts_v1,
)
from app.artwork.sanitize import clean_text, creative_context, scrub_text, source_denylist
from app.artwork.task_graph import (
    PROVIDER_CONFIG_REVISION,
    compile_task_graph,
    generation_keys,
    persist_task_graph,
)
from app.core.settings import Settings, ai_live_ready
from app.creative.context import CreativeContext, assemble
from app.intelligence.manifests import store_factory
from app.intelligence.vision import load_analysis_images, select_analysis_images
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
from app.schemas.ai import ProviderImage, StructuredRequest, StructuredResult
from app.schemas.creative import ProductIdeaSpecV1
from app.schemas.enums import (
    BlockerCode,
    DataOrigin,
    ImageRole,
    ProviderProfile,
    TemplateStatus,
)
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


def cap_options(
    draft: LayerPlanDraftV1, cap: int, failed: set[tuple[str, str]] | None = None
) -> tuple[LayerPlanDraftV1, list[str]]:
    """Test-budget safety net, last resort after asking Gemini to respect the cap.

    The default option and the single master (if any) are always kept. Options the option
    review left flagged (`failed`: layer id, option key) are dropped before passed ones;
    ties keep plan order. Dropped options are recorded in the warnings. 0 means unlimited.
    """
    if cap <= 0:
        return draft, []
    failed = failed or set()
    warnings: list[str] = []
    layers = []
    for layer in draft.layers:
        # A slot's options are member types (no drawing of their own): never capped.
        if (
            layer.type != LayerType.CHOICE
            or len(layer.options) <= cap
            or layer.role == "member_slot"
        ):
            layers.append(layer.model_dump(mode="json"))
            continue
        must = {o.key for o in layer.options if o.key == layer.default or o.derivation == "master"}
        keep = set(must)
        ranked = sorted(layer.options, key=lambda o: (layer.id, o.key) in failed)
        for option in ranked:
            if len(keep) >= max(cap, len(must)):
                break
            keep.add(option.key)
        data = layer.model_dump(mode="json")
        data["options"] = [o for o in data["options"] if o["key"] in keep]
        layers.append(data)
        dropped = [o.key for o in layer.options if o.key not in keep]
        warnings.append(
            f"options_capped:{layer.id}:{len(layer.options)}->{len(keep)}:dropped={','.join(dropped)}"
        )
    if not warnings:
        return draft, []
    payload = draft.model_dump(mode="json")
    payload["layers"] = layers
    payload["notes"] = [*draft.notes, *warnings]
    return LayerPlanDraftV1.model_validate(payload), warnings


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


def apply_source_limit(layer: DraftLayerV1, limit: int | None) -> DraftLayerV1:
    """The source field's max_length wins over the plan's: the real product never accepts
    more. Preset phrases are our own wording and stay pickable, so the limit never drops
    below the longest one; a longer sample is cut."""
    if not limit or layer.type != LayerType.TEXT:
        return layer
    floor = max((len(p) for p in layer.presets), default=1)
    new = max(min(layer.max_length or limit, limit), floor)
    update: dict[str, Any] = {"max_length": new} if new != layer.max_length else {}
    if layer.sample_text and len(layer.sample_text) > new and not layer.presets:
        update["sample_text"] = layer.sample_text[:new].rstrip() or layer.sample_text[:new]
    return layer.model_copy(update=update) if update else layer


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
    print_method: str | None = None,
    source_max_lengths: dict[str, int] | None = None,
) -> ArtworkPlanV1:
    layers: list[LayerSpecV1] = []
    regions: list[ReservedRegionV1] = []
    for order, item in enumerate(draft.layers, 1):
        if item.type == LayerType.TEXT:
            item = apply_source_limit(item, (source_max_lengths or {}).get(item.source_field or ""))
            # Format fields the model sometimes omits: fill safe defaults, never block.
            item = item.model_copy(
                update={
                    "framing": Framing.BOX,
                    "box": item.box or NormBox(x=0.1, y=0.84, w=0.8, h=0.1),
                    "max_length": item.max_length or 24,
                    "color": item.color or _darkest(draft.art_direction.palette),
                }
            )
        data = item.model_dump(exclude={"prompt_intent", "source_field"})
        data.update(
            order=order,
            box=to_px(item.box, canvas).model_dump()
            if item.box and item.framing == "box" and item.role != "subject_choice"
            else None,
        )
        if item.role == "subject_choice":
            # A swapped subject is drawn in its scene and cut out by comparison: it covers
            # the whole canvas. The draft's box is only a hint (kept for review).
            data["framing"] = Framing.CANVAS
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
            # Gemini's own choice when approved; otherwise the first approved font.
            if data.get("font_id") not in APPROVED_FONTS:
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
        if layer.type == LayerType.TEXT:
            from app.artwork.composer import fit_max_length

            layer = fit_max_length(layer, print_spec.dpi)
        layers.append(layer)
        if item.type in (LayerType.PHOTO, LayerType.TEXT) and layer.box:
            regions.append(
                ReservedRegionV1(id=item.id + "-reserved", kind=item.type.value, box=layer.box)
            )
    layers = arrange_layers(layers)
    # Every plan: a swapped subject above its scene, photos above drawn art (which leaves
    # their slots empty), frames above photos, real text on top; other layers keep the
    # planned order.
    top = {"subject_choice": 0.5, "photo": 1, "frame_overlay": 2, "text": 3}
    layers = [
        layer.model_copy(update={"order": index})
        for index, layer in enumerate(
            sorted(
                layers,
                key=lambda layer: (
                    top.get(
                        layer.role
                        if layer.role in ("frame_overlay", "subject_choice")
                        else str(layer.type),
                        0,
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
        and any(layer.type == LayerType.PHOTO for layer in layers)
    ):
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
        print_method=print_method,
        hanging_hole=print_method == "shaped_cutout"
        and str(blank.product_type or "").casefold() in HANGING_TYPES,
    )


# Products that usually hang from a hole in the item itself: used only until Gemini's
# survey of the product photos says so (see the planner), or when it is unavailable.
HANGING_TYPES = {"ornament", "keychain"}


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


_REQUIRED_MODEL_FIELDS = frozenset(
    {"concept_title", "style", "lighting", "label", "prompt_intent", "key"}
)


def _scrub_model_text(value: Any, denylist: set[str], path: str = "") -> Any:
    if isinstance(value, str):
        if not value:
            return value
        cleaned, changed = scrub_text(value, denylist)
        if changed:
            logger.info("model_text_scrubbed", field=path)
        field_name = path.rsplit(".", 1)[-1].split("[", 1)[0]
        if not cleaned and field_name in _REQUIRED_MODEL_FIELDS:
            raise PlanningError("unsafe_model_plan")
        return cleaned
    if isinstance(value, list):
        return [_scrub_model_text(item, denylist, f"{path}[{i}]") for i, item in enumerate(value)]
    if isinstance(value, dict):
        return {
            k: _scrub_model_text(v, denylist, f"{path}.{k}" if path else str(k))
            for k, v in value.items()
        }
    return value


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
        # Product photos first, then option thumbnails: the order Gemini sees them in.
        image_refs = (
            sorted(
                select_analysis_images(session, manifest, source),
                key=lambda ref: ref.item.role == ImageRole.CUSTOMIZATION_EXAMPLE,
            )
            if manifest and source
            else []
        )
        denylist = source_denylist(sources)
        safe_idea = _safe_data(spec.model_dump(mode="json"), denylist)
        product_tags = (
            [str(t) for t in _safe_data(product.product_tags or [], denylist) if t]
            if product
            else []
        )
        mechanism = context.features.personalization_profile or layer_plan_v1.fallback_profile(
            context.source_personalization
        )
        if isinstance(blank.spec, dict) and blank.spec.get("shape_mode") == "custom":
            # The blank itself is cut along the art: that fact outranks the photo guess.
            mechanism = mechanism.model_copy(update={"print_method": "shaped_cutout"})
        modules = layer_plan_v1.modules_for(mechanism)
        input_hash = canonical_hash(
            {
                "idea": spec.model_dump(mode="json"),
                "product_tags": product_tags,
                # What the planner is shown of the source form: a change there replans.
                "source_personalization": [
                    f.model_dump(mode="json") for f in context.source_personalization
                ],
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
                # Every fixed Muse edit prompt of the task graph: rewording one replans.
                "graph_prompts": {
                    name: value
                    for name, value in vars(task_graph).items()
                    if name.endswith("_PROMPT") and isinstance(value, str)
                },
                "separation": [
                    separation.SEPARATE_PROMPT,
                    separation.SEPARATE_RETRY,
                    separation.SEPARATE_ATTEMPTS,
                ],
                "character_graph": CHARACTER_GRAPH_VERSION,
                "plan_review": PLAN_REVIEW_VERSION,
                "prompt_review": prompt_review_v1.VERSION,
                "prompt_review_rounds": settings.artwork_prompt_review_rounds,
                "option_review": option_review_v1.VERSION,
                "option_review_rounds": settings.artwork_option_review_rounds,
                "mockup_spec": mockup_spec_v1.VERSION,
                "provider_config_revision": PROVIDER_CONFIG_REVISION,
                "model": settings.ai_reasoning_model,
                "limit": settings.artwork_max_canvas_px,
                "max_options_per_layer": settings.artwork_max_options_per_layer,
                "images": [
                    [str(ref.item.image_id), ref.item.content_key_hash, ref.digest]
                    for ref in image_refs
                ],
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
    # Source photos and option thumbnails go to Gemini as images, never as text.
    loaded, _ = load_analysis_images(store_factory(), image_refs)
    source_images = [
        {
            "index": number,
            "role": ref.item.role.value,
            "label": _safe_data(ref.item.label, denylist) if ref.item.label else None,
            "width": ref.item.width,
            "height": ref.item.height,
        }
        for number, (ref, _) in enumerate(loaded, start=1)
    ]
    plan_images = [image for _, image in loaded]
    photo_images = [
        image for ref, image in loaded if ref.item.role != ImageRole.CUSTOMIZATION_EXAMPLE
    ]
    photo_descriptors = [
        item
        for item, (ref, _) in zip(source_images, loaded, strict=True)
        if ref.item.role != ImageRole.CUSTOMIZATION_EXAMPLE
    ]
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

    async def structured(
        model: type[T],
        system: str,
        data: dict[str, Any],
        images: list[ProviderImage] | None = None,
    ) -> tuple[T, str | None]:
        schema = model.model_json_schema()
        if model in (PromptSetDraftV1, PromptReviewV1):
            schema["x-task-keys"] = data["task_keys"]
        request = StructuredRequest(
            system_instruction=system,
            untrusted_data_blocks=[json.dumps(data)],
            response_json_schema=schema,
            # Thinking tokens count toward the cap; a large plan (many options) needs room.
            max_output_tokens=32000,
            images=plan_images if images is None else images,
        )
        result = await call(request)

        async def repair(raw: str, errors: list[str]) -> str:
            if model is not MemberGroupDraftV1:  # each member type call may repair itself
                repairs.add(model.__name__)
            repaired = await call(
                request.model_copy(
                    update={
                        # Location + rule (never input values) so Gemini fixes the right field.
                        "system_instruction": system
                        + "\nYour previous answer broke these schema rules"
                        " (location:type:rule); return the full corrected answer: "
                        + json.dumps(errors)
                    }
                )
            )
            return repaired.raw_text

        return await validate_structured(
            result.raw_text, model, repair=repair if model.__name__ not in repairs else None
        ), result.model

    data = {
        "idea": safe_idea,
        "product_tags": product_tags,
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
        "available_fonts": font_catalogue(),
        "source_images": source_images,
        "max_options_per_layer": settings.artwork_max_options_per_layer,
    }
    # What the source listing lets a buyer type: a plan never allows more than that.
    source_limits = {
        f.key: f.max_length
        for f in spec.personalization.fields
        if f.type == "text" and f.max_length
    }
    # Member types: a skeleton call, then one small call per type (see member_planning).
    grouped = "member_groups" in modules
    if grouped:
        draft, model_id = await plan_members(structured, modules, data)
    else:
        draft, model_id = await structured(LayerPlanDraftV1, layer_plan_v1.compose(modules), data)
    scrubbed_draft = _scrub_model_text(draft.model_dump(mode="json"), denylist)
    draft = LayerPlanDraftV1.model_validate(scrubbed_draft)
    draft = repair_draft(draft, spec.personalization.fields)
    try:
        plan = build_plan(
            draft,
            idea_revision_id=idea_revision_id,
            blank=blank,
            template=template,
            match_id=context.match_id,
            canvas=canvas,
            print_spec=print_spec,
            print_method=mechanism.print_method,
            geometry=geometry,
            model=model_id,
            source_max_lengths=source_limits,
        )
    except (PlanningError, ValueError) as error:
        diagnostics = _contract_diagnostics(error)
        return _persist_blocked(
            sessions, idea_revision_id, blank.id, run_id, input_hash, diagnostics
        )
    # Advisory review only: never triggers a Gemini call. Only no_original_artwork blocks.
    counters = {field.repeat_by for field in spec.personalization.fields if field.repeat_by}
    idea_fields = [f.key for f in spec.personalization.fields if f.key not in counters]
    issues = review_draft(
        draft, context.source_personalization, modules, mechanism.max_subjects, idea_fields
    )
    if issues:
        logger.info(
            "layer_plan_review_advisory", issues=issues, idea_revision_id=str(idea_revision_id)
        )
        if any(i.startswith("no_original_artwork") for i in issues):
            return _persist_blocked(
                sessions,
                idea_revision_id,
                blank.id,
                run_id,
                input_hash,
                ["no_original_artwork"],
            )

    async def option_review_call(payload: dict[str, Any]) -> OptionReviewV1:
        reviewed, _ = await structured(OptionReviewV1, option_review_v1.SYSTEM, payload)
        return reviewed

    async def option_revise(
        current: LayerPlanDraftV1, failed: list[dict[str, str]], example_patterns: list[str]
    ) -> LayerPlanDraftV1:
        nonlocal plan, model_id
        # Gemini renames only the flagged options; code patches just those into the draft.
        replacements, _ = await structured(
            OptionReplacementsV1,
            option_review_v1.REVISE_SYSTEM,
            revise_payload(current, failed, example_patterns),
        )
        revised = apply_replacements(current, failed, replacements.replacements)
        revised_model = model_id
        scrubbed_revised = _scrub_model_text(revised.model_dump(mode="json"), denylist)
        revised = LayerPlanDraftV1.model_validate(scrubbed_revised)
        revised_plan = build_plan(
            revised,
            idea_revision_id=idea_revision_id,
            blank=blank,
            template=template,
            match_id=context.match_id,
            canvas=canvas,
            print_spec=print_spec,
            print_method=mechanism.print_method,
            geometry=geometry,
            model=revised_model,
            source_max_lengths=source_limits,
        )
        plan, model_id = revised_plan, revised_model
        return revised

    option_outcome = await review_options(
        draft=draft,
        rounds=settings.artwork_option_review_rounds,
        review=option_review_call,
        revise=option_revise,
    )
    draft = option_outcome.draft
    # Last resort only (Gemini was told the cap): drop flagged options first.
    capped, warned = cap_options(
        draft,
        settings.artwork_max_options_per_layer,
        {(u["layer_key"], u["option_key"]) for u in option_outcome.unresolved},
    )
    if warned:
        logger.warning("layer_plan_options_capped", warnings=warned)
        draft = capped
        plan = build_plan(
            draft,
            idea_revision_id=idea_revision_id,
            blank=blank,
            template=template,
            match_id=context.match_id,
            canvas=canvas,
            print_spec=print_spec,
            print_method=mechanism.print_method,
            geometry=geometry,
            model=model_id,
            source_max_lengths=source_limits,
        )
    for field_name, value in [
        ("art_direction.style", plan.art_direction.style),
        ("art_direction.lighting", plan.art_direction.lighting),
        *[(f"art_direction.motifs[{i}]", m) for i, m in enumerate(plan.art_direction.motifs)],
        *[(f"layers[{i}].label", layer.label) for i, layer in enumerate(plan.layers)],
    ]:
        if value:
            cleaned, changed = scrub_text(value, denylist)
            if changed:
                logger.info("model_text_scrubbed", field=field_name)
            if not cleaned:
                raise PlanningError("unsafe_model_plan")
    keys = generation_keys(plan)
    if isinstance(reasoning, MockStructuredProvider):
        register_fixtures(reasoning, keys)

    def prompt_data(task_keys: list[str]) -> dict[str, Any]:
        return {
            "art_direction": plan.art_direction.model_dump(mode="json"),
            "task_keys": task_keys,
            "layers": _safe_data(
                [layer.model_dump(mode="json") for layer in draft.layers], denylist
            ),
            "reserved_regions": [
                region.model_dump(mode="json") for region in plan.reserved_regions
            ],
            "source_images": photo_descriptors,
            "print_method": plan.print_method,
            "production_method_rules": layer_plan_v1.MODULES.get(plan.print_method or "")
            if plan.print_method in {"mono_engraving", "shaped_cutout", "wrap_print"}
            else None,
            # Parts that options change are drawn plain and neutral in the base image.
            "base_notes": base_notes(
                [layer for layer in plan.layers if layer.role.startswith("part_")]
            ),
        }

    def check_prompts(value: PromptSetDraftV1) -> None:
        for idx, prompt in enumerate(value.prompts):
            cleaned_prompt, changed = scrub_text(prompt.prompt, denylist)
            if changed:
                logger.info("model_text_scrubbed", field=f"prompts[{idx}].prompt")
            if not cleaned_prompt:
                raise PlanningError("unsafe_model_prompt")
            prompt.prompt = cleaned_prompt
            for attr in ("negative_constraints", "qa_expectations"):
                items = getattr(prompt, attr)
                new_items = []
                for j, item in enumerate(items):
                    cleaned_item, item_changed = scrub_text(item, denylist)
                    if item_changed:
                        logger.info("model_text_scrubbed", field=f"prompts[{idx}].{attr}[{j}]")
                    if cleaned_item:
                        new_items.append(cleaned_item)
                setattr(prompt, attr, new_items)

    prompts, _ = await structured(
        PromptSetDraftV1, task_prompts_v1.SYSTEM, prompt_data(keys), images=photo_images
    )
    check_prompts(prompts)
    source_image_ids = [
        ref.item.image_id for ref, _ in loaded if ref.item.role != ImageRole.CUSTOMIZATION_EXAMPLE
    ]

    async def review_call(payload: dict[str, Any]) -> PromptReviewV1:
        reviewed, _ = await structured(
            PromptReviewV1, prompt_review_v1.SYSTEM, payload, images=photo_images
        )
        return reviewed

    async def regenerate(
        flagged: dict[str, list[str]], previous: dict[str, Any]
    ) -> PromptSetDraftV1:
        fixed, _ = await structured(
            PromptSetDraftV1,
            task_prompts_v1.SYSTEM + "\nA review rejected your previous prompt for each task below."
            " Rewrite each listed task's prompt completely so that every failed criterion and"
            " issue is fixed, keeping what was right; return prompts only for the listed task"
            " keys. Failed criteria (with quoted evidence) and issues: " + json.dumps(flagged),
            {**prompt_data(list(flagged)), "previous_prompts": previous},
            images=photo_images,
        )
        check_prompts(fixed)
        return fixed

    review = await review_prompt_set(
        plan=plan,
        prompts=prompts,
        keys=keys,
        source_image_ids=source_image_ids,
        rounds=settings.artwork_prompt_review_rounds,
        review=review_call,
        regenerate=regenerate,
    )
    prompts = review.prompts
    plan.product_mockup, single_photos = await survey_product_photos(
        structured, photo_images, photo_descriptors, len(source_image_ids)
    )
    # Muse references show one product only when the listing has such a photo.
    reference_ids = reference_photo_ids(source_image_ids, single_photos)
    if plan.product_mockup is not None and reference_ids != source_image_ids:
        # Mockup tasks address photos by their number among the references.
        number = plan.product_mockup.photo_number
        photo_id = source_image_ids[number - 1] if 1 <= number <= len(source_image_ids) else None
        plan.product_mockup = (
            plan.product_mockup.model_copy(
                update={"photo_number": reference_ids.index(photo_id) + 1}
            )
            if photo_id in reference_ids
            else None
        )
    source_image_ids = reference_ids
    if plan.print_method == "shaped_cutout" and plan.product_mockup is not None:
        # The product photos say whether the item hangs from a hole of its own.
        plan.hanging_hole = plan.product_mockup.hangs_from_hole
    if plan.product_mockup is not None and plan.product_mockup.coverage == "full_face":
        # The supplier blank knows the real shape of the printable face.
        from app.artwork.mockup import BLANK_SHAPES

        blank_shape = str(blank.shape or "").strip().lower()
        if blank_shape:
            plan.product_mockup = plan.product_mockup.model_copy(
                update={"shape": BLANK_SHAPES.get(blank_shape, "contour")}
            )
    graph = compile_task_graph(plan, prompts, source_image_ids)
    for task in graph.tasks:
        if task.task_key == "mockup-base":
            task.params.update(
                planning_input_hash=input_hash,
                planner_schema="LayerPlanDraftV1",
                planner_prompt=layer_plan_v1.VERSION,
                task_prompt=task_prompts_v1.VERSION,
                planner_model=model_id,
                prompt_review=review.diagnostics() | {"version": prompt_review_v1.VERSION},
                option_review=option_outcome.diagnostics() | {"version": option_review_v1.VERSION},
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


async def locate_product_mockup(
    structured: Callable[..., Awaitable[tuple[Any, str | None]]],
    photo_images: list[ProviderImage],
    photo_descriptors: list[dict[str, Any]],
    photo_count: int,
) -> ProductMockupSpecV1 | None:
    located, _ = await survey_product_photos(
        structured, photo_images, photo_descriptors, photo_count
    )
    return located


def reference_photo_ids(ids: list[Any], single_photos: list[int]) -> list[Any]:
    """Photos Muse learns the product from: single-product photos (largest design first)
    when there is one, so a group shot never makes Muse draw several products at once."""
    singles = [ids[n - 1] for n in single_photos if 1 <= n <= len(ids)]
    return singles or list(ids)


async def survey_product_photos(
    structured: Callable[..., Awaitable[tuple[Any, str | None]]],
    photo_images: list[ProviderImage],
    photo_descriptors: list[dict[str, Any]],
    photo_count: int,
) -> tuple[ProductMockupSpecV1 | None, list[int]]:
    """The mockup photo, plus every usable single-product photo number, largest first."""
    """One advisory Gemini call: where each product photo shows the product's own design.

    Code picks the photo: a single-product photo first, then the one where the design
    covers the most pixels, so the mockup is large and shows no other product's design.
    Any failure only logs a warning; mockups are skipped and the plan is unaffected.
    """
    if not photo_images or not photo_count:
        return None, []
    try:
        survey: ProductMockupSurveyV1
        survey, _ = await structured(
            ProductMockupSurveyV1,
            mockup_spec_v1.SYSTEM,
            {
                "photos": [
                    {"photo_number": number, "label": item.get("label")}
                    for number, item in enumerate(photo_descriptors, start=1)
                ]
            },
            images=photo_images,
        )
    except Exception as error:  # advisory: never blocks the plan
        logger.warning("mockup_spec_skipped", reason=type(error).__name__)
        return None, []
    limit = min(photo_count, len(photo_images), len(photo_descriptors))
    candidates = [
        spec
        for spec in (photo.to_spec() for photo in survey.photos)
        if spec is not None and spec.photo_number <= limit
    ]
    located = max(
        candidates,
        key=lambda spec: (
            spec.single_product,
            _design_pixels(spec, photo_descriptors[spec.photo_number - 1]),
            -spec.photo_number,
        ),
        default=None,
    )
    logger.info(
        "mockup_spec_located",
        usable=located is not None,
        photo_number=located.photo_number if located else None,
        single_product=located.single_product if located else None,
        candidates=len(candidates),
        photo_count=photo_count,
        images=len(photo_images),
    )
    singles = [
        spec.photo_number
        for spec in sorted(
            (spec for spec in candidates if spec.single_product),
            key=lambda spec: -_design_pixels(spec, photo_descriptors[spec.photo_number - 1]),
        )
    ]
    return located, singles


def _design_pixels(spec: ProductMockupSpecV1, descriptor: dict[str, Any]) -> float:
    """Pixels the located design covers on the original photo (box is 0-1000 scaled)."""
    assert spec.box is not None
    width = descriptor.get("width") or 1000
    height = descriptor.get("height") or 1000
    return float(spec.box.w * width * spec.box.h * height) / 1_000_000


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
