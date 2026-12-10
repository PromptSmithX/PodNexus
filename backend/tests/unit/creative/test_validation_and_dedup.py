from decimal import Decimal
from uuid import uuid4

from app.ai.providers.mock import MockStructuredProvider
from app.creative.context import CreativeContext, TemplateContext
from app.creative.dedup import comparison, fingerprint
from app.creative.mock_fixtures import register_fixtures
from app.creative.prompts.creative_v1 import CreativeCandidatesV1, fill
from app.creative.validation import status, validate_spec
from app.schemas.creative import (
    IdeaDependencyV1,
    LayoutVariantV1,
    ProductIdeaSpecV1,
    VisibleWhenV1,
)
from app.schemas.enums import (
    Availability,
    DataOrigin,
    IdeaPipelineStatus,
    SupplierApproval,
    TemplateStatus,
)
from app.schemas.intelligence import CreativeFeaturesV1
from app.schemas.suppliers import (
    BlankPrintV1,
    BlankRevisionV1,
    DimensionsMMV1,
    GeometryShapeV1,
    PrintRegionGeometryV1,
    PrintRegionV1,
)


def _context(
    *,
    diameter: Decimal | None = Decimal("75"),
    width: Decimal | None = None,
    height: Decimal | None = None,
    with_template: bool = True,
) -> CreativeContext:
    supplier_id = uuid4()
    template_id = uuid4()
    manifest_id = uuid4()
    analysis_id = uuid4()
    match_id = uuid4()
    blank_revision_id = uuid4()
    evidence_id = uuid4()
    templates = (
        [
            TemplateContext(
                id=template_id,
                region_key="front",
                status=TemplateStatus.VERIFIED,
                geometry=PrintRegionGeometryV1(
                    coordinate_system="normalized_0_1",
                    canvas_w=1.0,
                    canvas_h=1.0,
                    safe=[GeometryShapeV1(rect=(0.1, 0.16, 0.8, 0.74))],
                    bleed=[GeometryShapeV1(rect=(0.05, 0.05, 0.9, 0.9))],
                    exclusion=[GeometryShapeV1(rect=(0.45, 0.04, 0.10, 0.10))],
                    side="front",
                ),
            )
        ]
        if with_template
        else []
    )
    return CreativeContext(
        manifest_id=manifest_id,
        analysis_id=analysis_id,
        match_id=match_id,
        blank_revision_id=blank_revision_id,
        data_origin=DataOrigin.FIXTURE,
        evidence_refs=[evidence_id],
        features=CreativeFeaturesV1(
            niche="friendship",
            recipients=["best_friend"],
            occasions=["birthday", "christmas"],
            emotional_value="shared_rituals",
            art_style="watercolor",
            pattern="botanical",
            layout="centered",
            palette=["#F4E8D8", "#426A68"],
            personalization_mechanisms=["count", "name"],
            selling_angle_hypothesis="Shared keepsake",
        ),
        blank=BlankRevisionV1(
            supplier_id=supplier_id,
            sku="DEMO-CERAMIC-CIRCLE",
            variant_key="3in",
            product_type="ornament",
            material="ceramic",
            shape="circle",
            shape_mode="fixed",
            dimensions_mm=DimensionsMMV1(width=width, height=height, diameter=diameter),
            print=BlankPrintV1(
                technology="sublimation",
                sides=1,
                regions=[
                    PrintRegionV1(
                        key="front",
                        template_id=template_id if with_template else None,
                        required_dpi=300,
                        bleed_mm=Decimal("2"),
                        safe_mask_ref=None,
                        exclusion_mask_ref=None,
                        allowed_formats=["png"],
                    )
                ],
            ),
            market="US",
            unit_cost=Decimal("2.50"),
            currency="USD",
            shipping_cost=Decimal("1.50"),
            lead_time_days=5,
            availability=Availability.AVAILABLE,
            approval_status=SupplierApproval.APPROVED,
            source_evidence_refs=[],
        ),
        templates=templates,
        prior_summaries=[],
    )


def _valid_spec(ctx: CreativeContext) -> ProductIdeaSpecV1:
    tpl_id = ctx.templates[0].id if ctx.templates else None
    return ProductIdeaSpecV1.model_validate(
        {
            "schema_version": "1.0",
            "title_en": "[MOCK] Coffee Constellations",
            "summary_vi": "[MOCK] Moi nguoi ban la mot tach ca phe trong chom sao.",
            "market_reference_ids": [str(ctx.manifest_id)],
            "evidence_refs": [str(e) for e in ctx.evidence_refs],
            "blank_revision_id": str(ctx.blank_revision_id),
            "target": {
                "niche": "friendship",
                "recipient": "best_friend",
                "occasion": ["birthday"],
                "emotion": "shared_rituals",
            },
            "concept": {
                "story": "Coffee cups arranged as a constellation",
                "selling_angle": "Personalize a shared ritual",
                "difference": "Radial constellation rather than back-view figures",
            },
            "art_direction": {
                "style": "hand-drawn watercolor",
                "pattern": "coffee stars",
                "palette": ["#F4E8D8", "#426A68"],
                "typography": "open-license readable serif",
            },
            "layout": {
                "coordinate_system": "normalized_0_1",
                "print_region": "front",
                "template_revision_id": str(tpl_id) if tpl_id else None,
                "zones": [
                    {"id": "cups", "rect": [0.20, 0.25, 0.60, 0.30], "asset_keys": ["cup_body"]},
                    {"id": "names", "rect": [0.15, 0.60, 0.70, 0.20], "asset_keys": ["name_text"]},
                ],
                "layout_variants": [
                    {"count_range": [1, 2], "strategy": "pair"},
                    {"count_range": [3, 4], "strategy": "arc"},
                ],
            },
            "personalization": {
                "fields": [
                    {
                        "key": "friend_count",
                        "type": "integer_select",
                        "options": [1, 2, 3, 4],
                        "min": 1,
                        "max": 4,
                        "required": True,
                    },
                    {
                        "key": "name",
                        "type": "text",
                        "repeat_by": "friend_count",
                        "max_length": 10,
                        "required": True,
                        "layer_slots": ["name_text"],
                    },
                ],
                "dependencies": [],
                "overflow_policy": "fit_then_reject",
                "defaults": {"friend_count": 2},
            },
            "asset_plan": [
                {"key": "cup_body", "kind": "illustration", "variants": [], "layer_order": 1},
                {"key": "name_text", "kind": "editable_text", "variants": [], "layer_order": 2},
            ],
            "visual_requests": [
                {"role": "concept_artwork", "reference_policy": "blank_geometry_only"},
                {"role": "product_mockup", "reference_policy": "original_artwork_plus_blank"},
            ],
            "production": {
                "status": "concept_only",
                "complexity": "medium",
                "risks": ["Verify type size at max count"],
                "designer_checks": ["font licensing", "supplier template"],
            },
        }
    )


def _failed_codes(report) -> set[str]:
    return {c.code for c in report.checks if not c.passed}


def test_valid_spec_is_review_ready() -> None:
    ctx = _context()
    spec = _valid_spec(ctx)
    report = validate_spec(spec, ctx)
    assert status(report) == IdeaPipelineStatus.REVIEW_READY
    assert _failed_codes(report) == set()


def test_dependency_cycle_rejected() -> None:
    ctx = _context()
    spec = _valid_spec(ctx)
    spec.personalization.dependencies = [
        IdeaDependencyV1(
            field="friend_count",
            visible_when=VisibleWhenV1(field="name", op="ne", value=""),
        ),
    ]
    # name already depends on friend_count via repeat_by -> cycle!
    report = validate_spec(spec, ctx)
    assert status(report) == IdeaPipelineStatus.NEEDS_REVIEW  # owner: non-essential findings warn
    assert "dependency_cycle" in _failed_codes(report)


def test_invalid_default_rejected() -> None:
    ctx = _context()
    spec = _valid_spec(ctx)
    spec.personalization.defaults = {"friend_count": 99}
    report = validate_spec(spec, ctx)
    assert status(report) == IdeaPipelineStatus.NEEDS_REVIEW  # owner: non-essential findings warn
    assert "invalid_default" in _failed_codes(report)


def test_repeat_counts_and_layout_coverage_rejected() -> None:
    ctx = _context()
    spec = _valid_spec(ctx)
    spec.layout.layout_variants = [LayoutVariantV1(count_range=(1, 2), strategy="pair")]
    spec.personalization.fields[1].repeat_by = "missing_field"
    report = validate_spec(spec, ctx)
    assert status(report) == IdeaPipelineStatus.NEEDS_REVIEW  # owner: non-essential findings warn
    assert "layout_count_coverage" in _failed_codes(report)
    assert "repeat_count" in _failed_codes(report)


def test_layout_overflow_readability_rejected() -> None:
    ctx = _context(diameter=Decimal("40"))  # Small 40mm ornament
    spec = _valid_spec(ctx)
    spec.personalization.fields[0].options = [1, 2, 3, 4, 5, 6]
    spec.personalization.fields[0].max = 6
    spec.personalization.fields[1].max_length = 18
    spec.layout.layout_variants.append(LayoutVariantV1(count_range=(5, 6), strategy="two_rows"))
    report = validate_spec(spec, ctx)
    assert status(report) == IdeaPipelineStatus.NEEDS_REVIEW  # owner: non-essential findings warn
    assert "text_readability" in _failed_codes(report)


def test_zone_in_hole_exclusion_and_outside_safe_rejected() -> None:
    ctx = _context()
    spec = _valid_spec(ctx)
    # Overlaps hanging hole at (0.45, 0.04, 0.10, 0.10) and extends outside safe y>=0.16
    spec.layout.zones[0].rect = (0.40, 0.05, 0.20, 0.15)
    report = validate_spec(spec, ctx)
    assert status(report) == IdeaPipelineStatus.NEEDS_REVIEW  # owner: non-essential findings warn
    assert "exclusion" in _failed_codes(report)
    assert "safe_region" in _failed_codes(report)


def test_missing_asset_slot_rejected() -> None:
    ctx = _context()
    spec = _valid_spec(ctx)
    spec.layout.zones[0].asset_keys.append("nonexistent_asset")
    report = validate_spec(spec, ctx)
    assert status(report) == IdeaPipelineStatus.NEEDS_REVIEW  # owner: non-essential findings warn
    assert "asset_slot" in _failed_codes(report)


def test_template_missing_needs_review_and_concept_only() -> None:
    ctx = _context(with_template=False)
    spec = _valid_spec(ctx)
    assert spec.production.status == "concept_only"
    report = validate_spec(spec, ctx)
    assert status(report) == IdeaPipelineStatus.NEEDS_REVIEW
    assert "template_missing" in _failed_codes(report)


def test_ip_heuristic_flags_needs_review() -> None:
    ctx = _context()
    spec = _valid_spec(ctx)
    spec.concept.story = "Mickey inspired holiday cups"
    report = validate_spec(spec, ctx)
    assert status(report) == IdeaPipelineStatus.NEEDS_REVIEW
    assert "ip_heuristic" in _failed_codes(report)


def test_mock_fixtures_pass_demo_circle_and_fail_tiny_blank() -> None:
    provider = MockStructuredProvider()

    demo_ctx = _context(diameter=Decimal("75"))
    register_fixtures(provider, demo_ctx)
    raw = provider.fixtures["CreativeCandidatesV1"]("digest", {})
    candidates = CreativeCandidatesV1.model_validate(raw)
    spec = fill(candidates.candidates[0], context=demo_ctx)
    assert "[MOCK]" in spec.title_en
    demo_report = validate_spec(spec, demo_ctx)
    assert status(demo_report) == IdeaPipelineStatus.REVIEW_READY

    tiny_ctx = _context(diameter=Decimal("8"))
    register_fixtures(provider, tiny_ctx)
    tiny_raw = provider.fixtures["CreativeCandidatesV1"]("digest", {})
    tiny_candidates = CreativeCandidatesV1.model_validate(tiny_raw)
    tiny_spec = fill(tiny_candidates.candidates[0], context=tiny_ctx)
    tiny_report = validate_spec(tiny_spec, tiny_ctx)
    assert (
        status(tiny_report) == IdeaPipelineStatus.NEEDS_REVIEW
    )  # owner: non-essential findings warn
    assert "text_readability" in _failed_codes(tiny_report)


def test_dedup_fingerprint_and_jaccard_comparison() -> None:
    ctx = _context()
    a = _valid_spec(ctx)
    b = _valid_spec(ctx)
    assert fingerprint(a, "ornament") == fingerprint(b, "ornament")
    b.concept.story = "Radial constellation of coffee cups arranged as a star map"
    assert fingerprint(a, "ornament") != fingerprint(b, "ornament")
    comp = comparison(a, b)
    assert float(str(comp["jaccard"])) >= 0.6
    assert "coffee" in comp["shared"]
