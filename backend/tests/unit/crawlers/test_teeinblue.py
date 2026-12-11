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
    assert len(result.fields) == 45

    by_key = {f.key: f for f in result.fields}
    tpl = by_key["template"]
    assert tpl.label_raw == "Choose Number Of Women"
    assert tpl.type == "radio"
    assert tpl.required is True
    assert [opt.value_raw for opt in tpl.options] == ["2", "3", "4", "5", "6"]

    design_color = by_key["choose_design_color"]
    assert design_color.label_raw == "Choose Design Color"
    assert design_color.type == "image_choice"
    assert design_color.required is True
    assert [opt.value_raw for opt in design_color.options] == [
        "COP-YL7016_bg1",
        "COP-YL7016_bg2",
        "COP-YL7016_bg3",
    ]
    assert design_color.options[0].thumbnail_ref.startswith("https://cdn.teeinblue.com/")

    quote = by_key["choose_quote"]
    assert quote.visible_when is None
    assert quote.constraints.get("varies_by") == "choose_design_color"
    assert len(quote.options) == 8

    outfit2 = by_key["choose_outfit_option_2_variant"]
    assert [opt.value_raw for opt in outfit2.options] == ["Coat", "Dress"]
    assert outfit2.parent_group == "woman #2"
    assert outfit2.visible_when is None

    hair1 = by_key["choose_hairstyle_1_variant"]
    hair2 = by_key["choose_hairstyle_2_variant"]
    assert hair1.label_raw == "Choose Hairstyle #1 Variant"
    assert hair2.label_raw == "Choose Hair Style #2 Variant"
    assert hair1.parent_group == "woman #1"
    assert hair2.parent_group == "woman #2"
    assert len(hair1.options) == 7
    assert len(hair2.options) == 7

    name1 = by_key["enter_name_1"]
    assert name1.label_raw == "Enter Name #1"
    assert name1.type == "text"
    assert name1.required is True
    assert name1.max_length == 12
    assert name1.options is None
    assert name1.repeat_by == "template"
    assert name1.index == 1
    assert name1.parent_group == "woman #1"
    assert name1.visible_when is None
    assert name1.constraints.get("varies_by") == "choose_design_color"

    name3 = by_key["enter_name_3"]
    assert name3.repeat_by == "template"
    assert name3.index == 3
    assert name3.parent_group == "woman #3"
    assert name3.visible_when == {"template": ["3", "4", "5", "6"]}
    assert name3.constraints.get("varies_by") == "choose_design_color"

    wings1 = by_key["add_wings_1"]
    assert wings1.visible_when is None
    assert wings1.constraints.get("show_by_default") is False
    assert wings1.constraints.get("varies_by") == "choose_design_color"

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
    assert len(result.fields) == 18

    by_key = {f.key: f for f in result.fields}
    tpl = by_key["template"]
    assert tpl.label_raw == "Choose Number Of States"
    assert [opt.value_raw for opt in tpl.options] == ["2", "3", "4", "5", "6", "7", "8"]

    quote = by_key["choose_quote"]
    assert quote.label_raw == "Choose Quote"
    assert quote.type == "radio"
    assert len(quote.options) == 7

    state1 = by_key["choose_state_color_1_variant"]
    assert state1.label_raw == "Choose State Color #1 Variant"
    assert state1.repeat_by == "template"
    assert state1.index == 1
    assert state1.parent_group == "state #1"
    assert state1.visible_when is None

    state3 = by_key["choose_state_color_3_variant"]
    assert state3.repeat_by == "template"
    assert state3.index == 3
    assert state3.parent_group == "state #3"
    assert state3.visible_when == {"template": ["3", "4", "5", "6", "7", "8"]}

    state8 = by_key["choose_state_color_8_variant"]
    assert state8.visible_when == {"template": ["8"]}


async def test_teeinblue_photo_acrylic_campaign() -> None:
    adapter = _make_adapter()
    result = await adapter.extract_personalization(PHOTO_ACRYLIC_URL, DeepCrawlBudget())
    assert result.has_personalization is True
    assert result.has_live_preview is True
    assert result.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE
    assert len(result.fields) == 2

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
    assert any("additional option" in p for p in result.unexplored_paths)
    letter = by_key["choose_initial_letter"]
    assert letter.options is not None and len(letter.options) == 26
    assert letter.visible_when == {"choose_your_option": [26351500, 26351504, 26351505]}
