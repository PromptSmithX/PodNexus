"""Synthetic ornaments: no storefront requests or downloaded swatches."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fetcher import FetchResult
from app.crawlers.parsing.document import Document, load_registry
from app.crawlers.sources.pawfecthouse.collection import discover
from app.crawlers.sources.pawfecthouse.product import extract
from app.crawlers.sources.pawfecthouse.teeinblue import parse_teeinblue_campaign
from app.schemas.enums import DataOrigin

NOW = datetime(2026, 12, 15, tzinfo=UTC)
CONTEXT = ExtractionContext(UUID(int=1), UUID(int=2), DataOrigin.FIXTURE, "test", "test")
REGISTRY = load_registry(Path("app/crawlers/sources/pawfecthouse/selectors.yaml"))


def document(html, url="https://pawfecthouse.com/pages/ornament"):
    return Document(
        FetchResult(
            final_url=url,
            status=200,
            content_type="text/html",
            content=html.encode(),
            headers={},
            fetched_at=NOW,
        ),
        CONTEXT,
        REGISTRY,
    )


def campaign(layers, categories=None, templates=None):
    return parse_teeinblue_campaign(
        json.dumps(
            {
                "artworks": [
                    {
                        "template_settings": {"label": "Choose Number Of People"},
                        "data": templates or [{"layers": layers}],
                    }
                ],
                "clipart_categories": categories or [],
            }
        ).encode(),
        "https://example.test/campaign.json",
        CONTEXT,
        NOW,
    )


def test_ornament_page_main_showcase_and_canonical_collections():
    page = discover(
        document("""<nav><a href="/products/outside">Outside</a></nav><main>
      <section class="swiper"><a href="/products/a?variant=1">A</a><a href="/products/a">A</a></section>
      <a href="/products/b">B</a><a href="https://other.test/products/c">Other</a>
      <a href="/collections/family-ornament?utm_source=x">Family</a>
      <a href="/collections/family-ornament/">Duplicate</a><a href="/collections/mugs">Mugs</a>
    </main>"""),
        "https://pawfecthouse.com/pages/ornament",
    )
    assert [p.source_url for p in page.products] == [
        "https://pawfecthouse.com/products/a",
        "https://pawfecthouse.com/products/b",
    ]
    assert page.collection_urls == ["https://pawfecthouse.com/collections/family-ornament"]


def test_ten_slots_count_and_text_defaults_are_canonical():
    templates = [
        {
            "name": str(count),
            "layers": [
                {
                    "id": f"name-{slot}",
                    "type": "text",
                    "form_label": f"Enter Name #{slot}",
                    "max_length": 12,
                }
                for slot in range(1, count + 1)
            ]
            + [
                {
                    "id": "family",
                    "type": "text",
                    "form_label": "Enter Family Name",
                    "max_length": 25,
                },
                {
                    "id": "year",
                    "type": "text",
                    "form_label": "Enter Year",
                    "max_length": 4,
                    "default_value": "2026",
                    "form_placeholder": "Year",
                },
                {"id": "noise", "type": "option", "form_label": "---"},
            ],
        }
        for count in range(2, 11)
    ]
    result = campaign([], templates=templates)
    assert len(result.fields) == 4
    count, name, family, year = result.fields
    assert count.type == "repeater_count"
    assert name.key == "enter_name" and name.label_raw == "Enter Name"
    assert name.is_repeatable and (name.repeat_min, name.repeat_max, name.repeat_by_key) == (
        2,
        10,
        "template",
    )
    assert family.max_length == 25
    assert (year.max_length, year.default_value, year.placeholder) == (4, "2026", "Year")
    assert result.personalization_kind == "choices_and_text" and result.is_prompt_eligible


def test_grouped_clipart_photo_flag_and_url_only_options():
    result = campaign(
        [
            {
                "id": "man",
                "type": "clipart",
                "form_type": "grouped_clipart",
                "grouped_clipart": 1,
                "form_label": "Choose Man's Option #1",
            },
            {"id": "photo", "type": "photo", "form_label": "Upload Photo"},
            {"id": "noise", "type": "text", "form_label": "==="},
        ],
        [
            {"id": 1, "name": "Man", "display_type": "image"},
            {
                "id": 2,
                "parent_id": 1,
                "name": "YOUNG MAN",
                "options": [{"name": "Skin 1", "url": "synthetic/skin.png"}],
            },
        ],
    )
    assert result.has_photo_upload and not result.is_prompt_eligible
    assert result.personalization_kind == "photo_upload"
    assert len(result.fields) == 3
    swatch = next(f for f in result.fields if f.label_raw == "YOUNG MAN")
    assert swatch.parent_field_key == "choose_man_s_option"
    assert swatch.options[0].image_url == "https://cdn.teeinblue.com/synthetic/skin.png"


def test_text_only_and_dom_photo():
    result = campaign([{"type": "text", "form_label": "Enter Name"}])
    assert result.personalization_kind == "text_only" and result.is_prompt_eligible
    photo = extract(
        document(
            '<main><h1>Photo Ornament</h1><label>Select Photo<input type="file"></label></main>',
            "https://pawfecthouse.com/products/photo",
        ),
        "https://pawfecthouse.com/products/photo",
    )
    assert photo.personalization.has_photo_upload
    assert not photo.personalization.is_prompt_eligible


def test_count_labels_are_not_confused_with_numeric_dependency_ids():
    from app.personalization import clean_schema
    from app.schemas.extraction import (
        PersonalizationField,
        PersonalizationOption,
        PersonalizationSchema,
    )

    schema = clean_schema(
        PersonalizationSchema(
            fields=[
                PersonalizationField(
                    key="count",
                    label_raw="Choose Number Of People",
                    type="select",
                    options=[
                        PersonalizationOption(value_raw=900002, label_raw="2"),
                        PersonalizationOption(value_raw=900010, label_raw="10"),
                    ],
                ),
                PersonalizationField(key="name_1", label_raw="Name #1", type="text"),
            ]
        )
    )
    assert (schema.fields[1].repeat_min, schema.fields[1].repeat_max) == (2, 10)


def test_shopify_ornament_variants_tags_and_hero():
    data = {
        "title": "Synthetic Ornament",
        "description": "<p>Family keepsake</p>",
        "tags": ["Acrylic", "Family"],
        "images": ["https://cdn.shopify.com/hero.png"],
        "options": ["Size"],
        "variants": [
            {"id": n, "title": size, "option1": size, "price": 1995, "is_best_seller": n == 2}
            for n, size in enumerate(["3.7 IN", "4.5 IN", "5.5 IN"], 1)
        ],
    }
    product = extract(
        document(
            f'<main><script type="application/json">{json.dumps(data)}</script></main>',
            "https://pawfecthouse.com/products/family",
        ),
        "https://pawfecthouse.com/products/family",
    )
    assert product.title == "Synthetic Ornament" and product.description_text == "Family keepsake"
    assert product.thumbnail_url == "https://cdn.shopify.com/hero.png"
    assert product.product_tags == ["Acrylic", "Family"]
    assert [v.size for v in product.variants] == ["3.7 IN", "4.5 IN", "5.5 IN"]
    assert str(product.variants[1].price) == "19.95" and product.variants[1].is_best_seller
