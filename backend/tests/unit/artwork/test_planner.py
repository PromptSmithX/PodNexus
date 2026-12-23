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


def make_plan(*, verified=True, draft=None, source_max_lengths=None):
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
        source_max_lengths=source_max_lengths,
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
    # Text-only / non-photo ornament plans should not be blocked by legacy photo/4-recolor rules.
    draft.layers = [layer for layer in draft.layers if layer.type != "photo"]
    draft.layers.pop()
    plan = make_plan(draft=draft)
    assert plan.blockers == []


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


def test_planner_keeps_approved_font_and_falls_back_otherwise():
    data = layer_fixture("0" * 64, {})
    texts = [layer for layer in data["layers"] if layer["type"] == "text"]
    assert len(texts) >= 2
    texts[0]["font_id"] = "cinzel-regular"
    texts[0]["text_transform"] = "upper"
    texts[1]["font_id"] = "made-up-font"
    plan = make_plan(draft=LayerPlanDraftV1.model_validate(data))
    fonts = {layer.id: layer.font_id for layer in plan.layers if layer.type == "text"}
    assert fonts[texts[0]["id"]] == "cinzel-regular"
    assert fonts[texts[1]["id"]] == "geist-regular"
    assert next(x for x in plan.layers if x.id == texts[0]["id"]).text_transform == "upper"
    assert plan.print_method is None


async def test_product_mockup_call_is_advisory_and_validated():
    from app.ai.providers.mock import MockStructuredProvider
    from app.artwork.contracts import (
        MockupPhotoV1,
        ProductMockupSpecV1,
        ProductMockupSurveyV1,
    )
    from app.artwork.layer_planner import locate_product_mockup
    from app.artwork.mock_fixtures import register_fixtures
    from app.schemas.ai import ProviderImage

    images = [ProviderImage(data=b"x", mime="image/png")] * 2
    descriptors = [{"index": 1, "label": None}, {"index": 2, "label": None}]
    good = ProductMockupSpecV1(
        usable=True, photo_number=2, box={"x": 100, "y": 100, "w": 200, "h": 100}
    )
    seen = {}

    async def returns(model, system, data, images=None):
        seen.update(model=model, photos=data["photos"], images=images)
        entry = MockupPhotoV1(photo_number=2, usable=True, x=100, y=100, w=200, h=100)
        return ProductMockupSurveyV1(photos=[entry]), "model"

    found = await locate_product_mockup(returns, images, descriptors, 2)
    assert found == good and seen["model"] is ProductMockupSurveyV1
    assert [p["photo_number"] for p in seen["photos"]] == [1, 2] and len(seen["images"]) == 2

    async def broken(*args, **kwargs):
        raise RuntimeError("provider exploded")

    assert await locate_product_mockup(broken, images, descriptors, 2) is None
    # a photo number beyond the usable source photos, or a "not usable" answer, skips mockups
    assert await locate_product_mockup(returns, images, descriptors, 1) is None
    assert await locate_product_mockup(returns, [], [], 0) is None

    async def unusable(*args, **kwargs):
        return ProductMockupSurveyV1(photos=[MockupPhotoV1(photo_number=1, usable=False)]), None

    assert await locate_product_mockup(unusable, images, descriptors, 2) is None
    # the offline fixture is a valid survey with a usable photo
    provider = MockStructuredProvider()
    register_fixtures(provider)
    fixture = provider.fixtures["ProductMockupSurveyV1"]("0" * 64, {})
    assert ProductMockupSurveyV1.model_validate(fixture).photos[0].usable


async def test_product_mockup_prefers_single_product_then_largest_design():
    from app.artwork.contracts import MockupPhotoV1, ProductMockupSurveyV1
    from app.artwork.layer_planner import locate_product_mockup
    from app.schemas.ai import ProviderImage

    images = [ProviderImage(data=b"x", mime="image/png")] * 4
    descriptors = [
        {"width": 2000, "height": 2000},  # group shot: big photo, design small
        {"width": 800, "height": 800},  # single product, design large
        {"width": 100, "height": 100},  # single product thumbnail, design fills it
        {"width": 800, "height": 800},  # single product, design smaller
    ]

    def spec(number, single, w, h):
        return MockupPhotoV1(
            usable=True, photo_number=number, single_product=single, x=0, y=0, w=w, h=h
        )

    survey = ProductMockupSurveyV1(
        photos=[
            spec(1, False, 300, 300),  # 600x600 px, but other products are in view
            spec(2, True, 200, 200),  # 160x160 px
            spec(3, True, 900, 900),  # 90x90 px
            spec(4, True, 100, 100),  # 80x80 px
        ]
    )

    async def returns(*args, **kwargs):
        return survey, None

    found = await locate_product_mockup(returns, images, descriptors, 4)
    assert found is not None and found.photo_number == 2

    # with no single-product photo, the largest design wins
    only_groups = ProductMockupSurveyV1(photos=[spec(1, False, 100, 100), spec(2, False, 400, 400)])

    async def groups(*args, **kwargs):
        return only_groups, None

    found = await locate_product_mockup(groups, images, descriptors, 4)
    assert found is not None and found.photo_number == 2

    # an entry whose box leaves the photo is dropped instead of failing the whole survey
    with_bad = ProductMockupSurveyV1(
        photos=[
            MockupPhotoV1(photo_number=2, usable=True, x=900, y=0, w=300, h=10),
            spec(4, True, 100, 100),
        ]
    )

    async def bad(*args, **kwargs):
        return with_bad, None

    found = await locate_product_mockup(bad, images, descriptors, 4)
    assert found is not None and found.photo_number == 4


def test_product_mockup_contract_rules():
    from pydantic import ValidationError

    from app.artwork.contracts import ProductMockupSpecV1

    with pytest.raises(ValidationError):
        ProductMockupSpecV1(usable=True)
    with pytest.raises(ValidationError):
        ProductMockupSpecV1(usable=True, box={"x": 900, "y": 0, "w": 200, "h": 10})
    assert ProductMockupSpecV1(usable=False).box is None


def test_reference_photos_prefer_single_product_shots():
    from app.artwork.layer_planner import reference_photo_ids

    ids = ["group", "close-up", "in-hand", "size-chart"]
    # Survey order: largest single-product design first; the group shot is dropped.
    assert reference_photo_ids(ids, [3, 2]) == ["in-hand", "close-up"]
    # No single-product photo: keep every photo as before.
    assert reference_photo_ids(ids, []) == ids
    assert reference_photo_ids(ids, [9]) == ids


def test_source_max_length_wins_over_the_plan_value():
    data = layer_fixture("0" * 64, {})
    name = next(layer for layer in data["layers"] if layer["type"] == "text")
    name["source_field"], name["max_length"] = "buyer_name", 20
    name["sample_text"] = "Alexandria"
    plan = make_plan(
        draft=LayerPlanDraftV1.model_validate(data), source_max_lengths={"buyer_name": 8}
    )
    layer = next(x for x in plan.layers if x.id == name["id"])
    assert layer.max_length <= 8 and layer.sample_text == "Alexandr"
    # a source field with a larger limit never raises the plan's own value
    plan = make_plan(
        draft=LayerPlanDraftV1.model_validate(data), source_max_lengths={"buyer_name": 40}
    )
    assert next(x for x in plan.layers if x.id == name["id"]).max_length <= 20


def test_preset_phrases_stay_pickable_under_a_source_limit():
    from app.artwork.layer_planner import apply_source_limit

    data = layer_fixture("0" * 64, {})
    name = next(layer for layer in data["layers"] if layer["type"] == "text")
    name["presets"] = ["Love you", "Forever and always"]
    draft = LayerPlanDraftV1.model_validate(data)
    layer = next(x for x in draft.layers if x.id == name["id"])
    assert apply_source_limit(layer, 10).max_length == len("Forever and always")
    assert apply_source_limit(layer, None) is layer
