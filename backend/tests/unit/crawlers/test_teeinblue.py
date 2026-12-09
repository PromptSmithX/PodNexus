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
    assert len(result.fields) == 33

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
    assert len(design_color.options) == 3
    assert design_color.options[0].thumbnail_ref.startswith("https://cdn.teeinblue.com/")

    name1 = by_key["enter_name_1"]
    assert name1.label_raw == "Enter Name #1"
    assert name1.type == "text"
    assert name1.required is True
    assert name1.max_length == 12
    assert name1.options is None
    assert name1.repeat_by == "template"
    assert name1.index == 1

    name3 = by_key["enter_name_3"]
    assert name3.repeat_by == "template"
    assert name3.index == 3
    assert isinstance(name3.visible_when, dict)
    assert name3.visible_when["template"] == ["3", "4", "5", "6"]
    assert "choose_design_color" in name3.visible_when

    wings1 = by_key["add_wings_1"]
    assert isinstance(wings1.visible_when, dict)
    assert wings1.visible_when.get("show_by_default") is False

    # Evidence points to campaign JSON URL
    campaign_url = (
        "https://api.teeinblue.com/api/merchant/campaigns/10510949056801.json"
        "?shop=newpawfecthouse.myshopify.com"
    )
    assert all(ev.url == campaign_url for ev in result.evidence)
    assert all(ev.method == EvidenceMethod.JSON_LD for ev in result.evidence)
    assert all("teeinblue_campaign_json" in (ev.selector_or_json_path or "") for ev in result.evidence)


async def test_teeinblue_long_distance_acrylic_campaign() -> None:
    adapter = _make_adapter()
    result = await adapter.extract_personalization(LONG_DISTANCE_URL, DeepCrawlBudget())
    assert result.has_personalization is True
    assert result.has_live_preview is True
    assert result.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE
    assert len(result.fields) == 10

    by_key = {f.key: f for f in result.fields}
    tpl = by_key["template"]
    assert tpl.label_raw == "Choose Number Of States"
    assert [opt.value_raw for opt in tpl.options] == ["2", "3", "4", "5", "6", "7", "8"]

    quote = by_key["choose_quote"]
    assert quote.label_raw == "Choose Quote"
    assert quote.type == "radio"
    assert len(quote.options) == 7

    state1 = by_key["choose_state_color_1"]
    assert state1.label_raw == "Choose State Color #1"
    assert state1.repeat_by == "template"
    assert state1.index == 1
    assert state1.visible_when is None

    state3 = by_key["choose_state_color_3"]
    assert state3.repeat_by == "template"
    assert state3.index == 3
    assert state3.visible_when == {"template": ["3", "4", "5", "6", "7", "8"]}

    state8 = by_key["choose_state_color_8"]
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
