from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.artwork.contracts import Canvas, LayerPlanDraftV1, NormBox, PrintSpecV1
from app.artwork.geometry_px import to_px, validate_boxes
from app.artwork.layer_planner import PlanningError, build_plan, canvas_from_geometry
from app.artwork.mock_fixtures import layer_fixture
from app.artwork.prompt_compiler import canonical_hash
from app.core.settings import Settings
from app.models import BlankRevision, PrintTemplate
from app.schemas.suppliers import PrintRegionGeometryV1


def geometry():
    return PrintRegionGeometryV1(
        coordinate_system="normalized_0_1",
        canvas_w=1,
        canvas_h=1,
        safe=[{"rect": [0, 0, 1, 1]}],
        bleed=[],
        exclusion=[],
        side="front",
    )


def make_plan(*, verified=True, draft=None):
    return build_plan(
        draft or LayerPlanDraftV1.model_validate(layer_fixture("0" * 64, {})),
        idea_revision_id=UUID(int=1),
        blank=BlankRevision(
            id=UUID(int=2),
            product_type="ornament",
            shape="circle",
            external_ids={},
            geometry_status="verified" if verified else "partial",
            url_kind="unknown",
        ),
        template=PrintTemplate(id=UUID(int=3), status="verified"),
        match_id=UUID(int=4),
        canvas=Canvas(width=1200, height=1200),
        print_spec=PrintSpecV1(
            width_mm=101.6 if verified else None,
            height_mm=101.6 if verified else None,
            dpi=300 if verified else None,
            source="SYNTHETIC",
        ),
        geometry=geometry(),
        model=None,
    )


@pytest.mark.parametrize("verified,grade", [(True, "production"), (False, "draft")])
def test_geometry_grade_and_deterministic_hash(verified, grade):
    plan = make_plan(verified=verified)
    assert plan.package_grade == grade
    assert bool(plan.blockers) != verified
    assert canonical_hash(plan.model_dump(mode="json")) == canonical_hash(
        make_plan(verified=verified).model_dump(mode="json")
    )
    assert all(layer.font_id == "geist-regular" for layer in plan.layers if layer.type == "text")
    assert next(layer.mask_shape for layer in plan.layers if layer.type == "photo") == "ellipse"


def test_rounding_clamping_and_boundaries():
    assert to_px(
        NormBox(x=0.111, y=0.222, w=0.889, h=0.778), Canvas(width=101, height=99)
    ).model_dump() == {"x": 11, "y": 21, "w": 90, "h": 78}
    with pytest.raises(ValueError):
        NormBox(x=0.9, y=0.9, w=0.2, h=0.2)


def test_overlap_small_text_and_unsafe_geometry_rejected():
    plan = make_plan()
    photo = plan.layers[1].box
    plan.layers[2].box = photo
    assert "name:text_photo_overlap" in validate_boxes(plan.layers, plan.canvas)
    plan.layers[2].box = plan.layers[2].box.model_copy(update={"h": 1})
    assert "name:text_height_below_3_percent" in validate_boxes(plan.layers, plan.canvas)
    geo_data = geometry().model_dump()
    geo_data["safe"] = [{"rect": [0, 0, 0.1, 0.1]}]
    # Validate the mutated wire data before geometry use.
    geo = PrintRegionGeometryV1.model_validate(geo_data)
    assert any(
        "outside_safe_area" in error for error in validate_boxes(plan.layers, plan.canvas, geo)
    )


def test_ornament_guard():
    draft = LayerPlanDraftV1.model_validate(layer_fixture("0" * 64, {}))
    draft.layers.pop()
    with pytest.raises(PlanningError, match="invalid_layer_geometry"):
        make_plan(draft=draft)


def test_canvas_does_not_invent_dpi_and_blocks_oversize():
    context = SimpleNamespace(
        blank=SimpleNamespace(
            print=SimpleNamespace(regions=[SimpleNamespace(key="front", required_dpi=None)]),
            dimensions_mm=SimpleNamespace(
                width=Decimal("100"), height=Decimal("100"), diameter=None
            ),
        )
    )
    blank = BlankRevision(
        external_ids={"canvas_width_px": "1200", "canvas_height_px": "1200"},
        geometry_status="partial",
    )
    template = PrintTemplate(region_key="front", geometry=geometry().model_dump(mode="json"))
    canvas, physical, _ = canvas_from_geometry(context, blank, template, Settings())
    assert canvas.width == 1200 and physical.dpi is None and physical.width_mm is None
    blank.external_ids = {}
    with pytest.raises(PlanningError, match="BLOCKED_GEOMETRY"):
        canvas_from_geometry(context, blank, template, Settings())
    blank.external_ids = {"canvas_width_px": "12000", "canvas_height_px": "12000"}
    with pytest.raises(PlanningError, match="BLOCKED_GEOMETRY"):
        canvas_from_geometry(context, blank, template, Settings())


def test_printify_px_only_blank_yields_production_plan():
    context = SimpleNamespace(
        blank=SimpleNamespace(
            print=SimpleNamespace(regions=[SimpleNamespace(key="front", required_dpi=None)]),
            dimensions_mm=SimpleNamespace(width=None, height=None, diameter=None),
        )
    )
    blank = BlankRevision(
        id=UUID(int=2),
        product_type="ornament",
        shape="circle",
        external_ids={"connector": "printify"},
        geometry_status="verified",
        url_kind="unknown",
    )
    template = PrintTemplate(
        id=UUID(int=3),
        region_key="front",
        status="verified",
        geometry=PrintRegionGeometryV1(
            coordinate_system="normalized_0_1",
            canvas_w=1200,
            canvas_h=1200,
            safe=[{"rect": [0, 0, 1, 1]}],
            bleed=[],
            exclusion=[],
            side="front",
        ).model_dump(mode="json"),
    )
    canvas, spec, geo = canvas_from_geometry(context, blank, template, Settings())
    assert (canvas.width, canvas.height) == (1200, 1200)
    assert spec.width_mm is None and spec.dpi is None
    plan = build_plan(
        LayerPlanDraftV1.model_validate(layer_fixture("0" * 64, {})),
        idea_revision_id=UUID(int=1),
        blank=blank,
        template=template,
        match_id=UUID(int=4),
        canvas=canvas,
        print_spec=spec,
        geometry=geo,
        model=None,
    )
    assert plan.package_grade == "production" and not plan.blockers
