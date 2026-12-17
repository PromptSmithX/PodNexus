import json
from datetime import UTC, datetime
from uuid import UUID

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.sources.pawfecthouse.adapter import Adapter
from app.schemas.enums import Coverage, DataOrigin, EvidenceMethod
from app.schemas.extraction import DeepCrawlBudget, PersonalizationResult

CAPTURED = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)

CERAMIC_URL = "https://pawfecthouse.com/products/custom-ceramic-ornament-personalized-best-friend-christmas-birthday-gifts-for-women-besties-sisters-bff-good-vibes-great-memories"
LONG_DISTANCE_URL = "https://pawfecthouse.com/products/custom-long-distance-acrylic-ornament-personalized-christmas-birthday-gifts-for-mom-dad-brother-sister-connected-by-heart-never-apart"
PHOTO_ACRYLIC_URL = "https://pawfecthouse.com/products/custom-photo-acrylic-ornament-personalized-christmas-birthday-gifts-for-kids-christmas-wonder-in-tiny-hands"
BLANKET_URL = "https://pawfecthouse.com/products/custom-blanket-personalized-birthday-gifts-for-mom-dad-brother-sister-wrapped-in-lots-of-love"


def _make_adapter() -> Adapter:
    fetcher = FixtureFetcher("pawfecthouse_live", clock=lambda: CAPTURED)
    context = ExtractionContext(
        source_id=UUID(int=1),
        crawl_run_id=UUID(int=2),
        data_origin=DataOrigin.FIXTURE,
        parser_version="0.2.0",
        selector_version="0.1.0",
    )
    return Adapter(fetcher, context)


async def test_teeinblue_ceramic_campaign() -> None:
    adapter = _make_adapter()
    result = await adapter.extract_personalization(CERAMIC_URL, DeepCrawlBudget())
    assert isinstance(result, PersonalizationResult)
    assert result.has_personalization is True
    assert result.has_live_preview is True
    assert result.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE
    assert len(result.fields) == 19
    by_key = {f.key: f for f in result.fields}
    count = by_key["template"]
    assert count.label_raw == "Choose Number Of Women"
    assert count.type == "repeater_count"
    assert [opt.value_raw for opt in count.options] == ["2", "3", "4", "5", "6"]
    assert len(by_key["choose_hairstyle"].options) == 7
    assert by_key["choose_hairstyle_neck_length"].parent_option_key == "Neck Length"
    assert len(by_key["choose_hairstyle_neck_length"].options) == 15
    assert (
        by_key["choose_hairstyle_neck_length"]
        .options[0]
        .image_url.startswith("https://cdn.teeinblue.com/")
    )
    name = by_key["enter_name"]
    assert name.label_raw == "Enter Name" and name.max_length == 12
    assert name.required and name.type == "text" and name.options is None
    assert name.is_repeatable and name.repeat_by_key == "template"
    assert (name.repeat_min, name.repeat_max) == (2, 6)
    assert all("#" not in (f.label_raw or "") for f in result.fields)
    assert not result.has_photo_upload and result.is_prompt_eligible

    # Evidence points to campaign JSON URL
    campaign_url = (
        "https://api.teeinblue.com/api/merchant/campaigns/10510949056801.json"
        "?shop=newpawfecthouse.myshopify.com"
    )
    assert all(ev.url == campaign_url for ev in result.evidence)
    assert all(ev.method == EvidenceMethod.JSON_LD for ev in result.evidence)
    assert all(
        "teeinblue_campaign_json" in (ev.selector_or_json_path or "") for ev in result.evidence
    )


async def test_teeinblue_long_distance_acrylic_campaign() -> None:
    adapter = _make_adapter()
    result = await adapter.extract_personalization(LONG_DISTANCE_URL, DeepCrawlBudget())
    assert result.has_personalization is True
    assert result.has_live_preview is True
    assert result.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE
    assert len(result.fields) == 10
    by_key = {f.key: f for f in result.fields}
    assert by_key["template"].label_raw == "Choose Number Of States"
    assert len(by_key["choose_quote"].options) == 7
    state = by_key["choose_state_color"]
    assert state.is_repeatable and state.repeat_by_key == "template"
    assert (state.repeat_min, state.repeat_max) == (2, 8)
    assert len(state.options) == 7
    for f in result.fields[3:]:
        assert f.parent_field_key == "choose_state_color"
        assert len(f.options) == 52
    assert all("#" not in (f.label_raw or "") for f in result.fields)


async def test_teeinblue_photo_acrylic_campaign() -> None:
    adapter = _make_adapter()
    result = await adapter.extract_personalization(PHOTO_ACRYLIC_URL, DeepCrawlBudget())
    assert result.has_personalization is True
    assert result.has_live_preview is True
    assert result.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE
    assert len(result.fields) == 2
    assert result.has_photo_upload and not result.is_prompt_eligible
    assert result.personalization_kind == "photo_upload"

    by_key = {f.key: f for f in result.fields}
    photo = by_key["upload_photo"]
    assert photo.label_raw == "Upload Photo"
    assert photo.type == "file"
    assert photo.required is True
    assert photo.options is None

    name = by_key["enter_name"]
    assert name.label_raw == "Enter Name"
    assert name.type == "text"
    assert name.required is True
    assert name.max_length == 12
    assert name.options is None


async def test_teeinblue_blanket_campaign() -> None:
    adapter = _make_adapter()
    result = await adapter.extract_personalization(BLANKET_URL, DeepCrawlBudget())
    assert result.has_personalization is True
    assert result.has_live_preview is True
    assert result.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE
    assert len(result.fields) == 2

    by_key = {f.key: f for f in result.fields}
    bg = by_key["choose_background_color"]
    assert bg.label_raw == "Choose Background Color"
    assert bg.type == "image_choice"
    assert bg.required is True
    assert len(bg.options) == 18

    name = by_key["enter_name"]
    assert name.label_raw == "Enter Name"
    assert name.type == "text"
    assert name.required is True
    assert name.max_length == 12


def test_teeinblue_partial_dependency_maps_to_option_value_raw() -> None:
    import json

    from app.crawlers.sources.pawfecthouse.teeinblue import parse_teeinblue_campaign

    payload = {
        "config": {"show_preview": True},
        "clipart_categories": [
            {
                "id": 100,
                "display_type": "image",
                "options": [
                    {"id": 1, "name": "Style A", "url": "users/1/a.webp"},
                    {"id": 2, "name": "Style B", "url": "users/1/b.webp"},
                ],
            }
        ],
        "artworks": [
            {
                "id": 1,
                "data": [
                    {
                        "name": "1",
                        "layers": [
                            {
                                "id": "layer-ctrl",
                                "type": "clipart-category",
                                "customization_type": "normal",
                                "visible": True,
                                "required": True,
                                "form_label": "Choose Style",
                                "clipart": 100,
                            },
                            {
                                "id": "layer-dep",
                                "type": "text",
                                "customization_type": "normal",
                                "visible": True,
                                "required": False,
                                "form_label": "Extra Note",
                                "dependency": {
                                    "match_type": "all",
                                    "show_by_default": False,
                                    "dependencies": [
                                        {"element": "layer-ctrl", "value": ["users/1/b.webp"]}
                                    ],
                                },
                            },
                        ],
                    }
                ],
            }
        ],
    }
    ctx = ExtractionContext(UUID(int=1), UUID(int=2), DataOrigin.FIXTURE, "0.2.0", "0.1.0")
    res = parse_teeinblue_campaign(
        json.dumps(payload).encode("utf-8"),
        "https://api.teeinblue.com/api/merchant/campaigns/1.json?shop=test.myshopify.com",
        ctx,
        CAPTURED,
    )
    by_key = {f.key: f for f in res.fields}
    note = by_key["extra_note"]
    assert note.visible_when == {"choose_style": ["Style B"]}
    assert note.constraints.get("show_by_default") is False


def _parse_fixture(name: str) -> PersonalizationResult:
    from pathlib import Path

    from app.crawlers.sources.pawfecthouse.teeinblue import parse_teeinblue_campaign

    path = Path(__file__).resolve().parents[2] / "fixtures/pawfecthouse_live/teeinblue" / name
    context = ExtractionContext(
        source_id=UUID(int=1),
        crawl_run_id=UUID(int=2),
        data_origin=DataOrigin.FIXTURE,
        parser_version="0.2.0",
        selector_version="0.1.0",
    )
    return parse_teeinblue_campaign(
        path.read_bytes(), "https://api.teeinblue.com/x.json", context, CAPTURED
    )


def test_teeinblue_single_clipart_layer_is_a_choice_field() -> None:
    result = _parse_fixture("clipart-skin.json")
    assert result.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE
    assert [f.key for f in result.fields] == ["choose_skin_color"]
    field = result.fields[0]
    assert field.type == "image_choice"
    assert field.required is True
    assert field.options is not None and len(field.options) == 6


def test_teeinblue_option_layer_and_static_cliparts() -> None:
    result = _parse_fixture("option-letter.json")
    by_key = {f.key: f for f in result.fields}
    # Locked/static clipart layers (backgrounds, wings art) are not fields.
    assert set(by_key) == {"choose_your_option", "choose_initial_letter", "enter_name"}
    option = by_key["choose_your_option"]
    # Labels are unknown, but the dependent layers name each value: count is inferred.
    assert option.type == "select" and option.options is not None
    assert [o.value_raw for o in option.options] == [26351500 + i for i in (0, 2, 3, 4, 5, 6)]
    assert option.options_status == "partial"
    # Its values live outside the campaign JSON, so coverage is honest about it.
    assert result.coverage == Coverage.PARTIAL
    assert result.unexplored_paths == ["choose_your_option: option labels require rendered DOM"]
    letter = by_key["choose_initial_letter"]
    assert letter.options is not None and len(letter.options) == 26
    assert letter.visible_when == {"choose_your_option": [26351500, 26351504, 26351505]}


def test_teeinblue_maps_new_layer_types_and_filters_product_tags() -> None:
    from app.crawlers.sources.pawfecthouse.teeinblue import parse_teeinblue_campaign

    payload = {
        "id": 9001,
        "title": "Sports & Location Ornament",
        "product_tags": (
            "sku=AOP-01, rnd=Y, designer=Alice, epm=bob, custom=yes, "
            "TIB-product, ALL, US, dup listing, use_ornament_discounts, "
            "jmrv_test, ornament, ceramic ornament, christmas, baseball, ornament"
        ),
        "clipart_categories": [
            {
                "id": 2589917,
                "name": "Frame Sports",
                "options": [
                    {"id": 1, "name": "Baseball", "url": "users/1/baseball.webp"},
                    {"id": 2, "name": "Soccer", "url": "users/1/soccer.webp"},
                ],
            }
        ],
        "artworks": [
            {
                "id": 1,
                "data": [
                    {
                        "name": "1",
                        "layers": [
                            {
                                "id": "layer-curve",
                                "type": "curve-text",
                                "customization_type": "normal",
                                "visible": True,
                                "required": True,
                                "form_label": "Curved Top Name",
                                "form_input_type": "text",
                                "max_length": 12,
                            },
                            {
                                "id": "layer-frame",
                                "type": "clipart-frame",
                                "customization_type": "normal",
                                "visible": True,
                                "required": True,
                                "form_label": "Choose Sport Frame",
                                "clipart": 2589917,
                            },
                            {
                                "id": "layer-loc",
                                "type": "text-to-image",
                                "customization_type": "normal",
                                "visible": True,
                                "required": False,
                                "form_label": "Enter Location",
                            },
                            {
                                "id": "layer-add-opt",
                                "type": "additional-option",
                                "customization_type": "normal",
                                "visible": True,
                                "required": True,
                                "form_label": "Choose Variant Style",
                                "additional_option": 77123,
                            },
                            {
                                "id": "layer-dep-child",
                                "type": "text",
                                "customization_type": "normal",
                                "visible": True,
                                "required": False,
                                "form_label": "Custom Back Note",
                                "dependency": {
                                    "match_type": "all",
                                    "show_by_default": False,
                                    "dependencies": [
                                        {"element": "layer-add-opt", "value": [551, 552]}
                                    ],
                                },
                            },
                        ],
                    }
                ],
            }
        ],
    }
    ctx = ExtractionContext(UUID(int=1), UUID(int=2), DataOrigin.FIXTURE, "0.2.0", "0.1.0")
    res = parse_teeinblue_campaign(
        json.dumps(payload).encode("utf-8"),
        "https://api.teeinblue.com/api/merchant/campaigns/9001.json?shop=test.myshopify.com",
        ctx,
        CAPTURED,
    )
    assert res.product_tags == ["ornament", "ceramic ornament", "christmas", "baseball"]
    by_key = {f.key: f for f in res.fields}
    assert by_key["curved_top_name"].type == "text"
    assert by_key["curved_top_name"].max_length == 12
    assert by_key["curved_top_name"].constraints.get("teeinblue_layer_type") == "curve-text"
    assert by_key["choose_sport_frame"].type == "image_choice"
    assert [o.label_raw for o in by_key["choose_sport_frame"].options or []] == [
        "Baseball",
        "Soccer",
    ]
    assert by_key["choose_sport_frame"].constraints.get("teeinblue_layer_type") == "clipart-frame"
    assert by_key["enter_location"].type == "text"
    assert by_key["enter_location"].constraints.get("teeinblue_layer_type") == "text-to-image"
    add_opt = by_key["choose_variant_style"]
    assert add_opt.type == "select"
    assert add_opt.options_status == "partial"
    assert [o.value_raw for o in add_opt.options or []] == [551, 552]
    assert res.coverage == Coverage.PARTIAL
    assert any("choose_variant_style" in p for p in res.unexplored_paths)
