"""SYNTHETIC minimized two-level clipart groups, never competitor JSON."""

import json
from datetime import UTC, datetime
from uuid import UUID

from app.crawlers.base.context import ExtractionContext
from app.crawlers.sources.pawfecthouse.teeinblue import parse_teeinblue_campaign
from app.creative.context import source_fields


def parse(children):
    payload = dict(
        data_origin="fixture",
        clipart_categories=[dict(id=1, name="SYNTHETIC Hair", display_type="image"), *children],
        artworks=[
            dict(
                data=[
                    dict(
                        layers=[
                            dict(
                                id="synthetic",
                                type="group-clipart-categories",
                                grouped_clipart=1,
                                form_label="Hair",
                                visible=True,
                            )
                        ]
                    )
                ]
            )
        ],
    )
    context = ExtractionContext(
        source_id=UUID(int=1),
        crawl_run_id=UUID(int=2),
        data_origin="fixture",
        parser_version="SYNTHETIC",
        selector_version="SYNTHETIC",
    )
    return parse_teeinblue_campaign(
        json.dumps(payload).encode(),
        "https://example.test/synthetic.json",
        context,
        datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_two_level_variant_and_styles_matching_names_and_position():
    result = parse(
        [
            dict(
                id=2,
                parent_id=1,
                name="Blond",
                thumbnail="synthetic/blond.png",
                options=[
                    dict(name="Blond Bob", thumbnail="synthetic/bob.png"),
                    dict(name="Blond Braid", thumbnail="synthetic/braid.png"),
                ],
            ),
            dict(
                id=3,
                parent_id=1,
                name="Brown",
                options=[dict(name="Brown Braid"), dict(name="Brown Bob")],
            ),
            dict(
                id=4,
                parent_id=1,
                name="Red",
                options=[dict(name="Different 1"), dict(name="Different 2")],
            ),
        ]
    )
    variant, blond, brown, red = result.fields
    assert variant.key == "hair" and len(variant.options) == 3
    assert [o.label_raw for o in blond.options] == ["Blond Bob", "Blond Braid"]
    assert [o.label_raw for o in brown.options] == ["Brown Braid", "Brown Bob"]
    assert [o.label_raw for o in red.options] == ["Different 1", "Different 2"]
    assert blond.parent_field_key == "hair" and blond.parent_option_key == "Blond"
    assert blond.options[0].image_url.endswith("synthetic/bob.png")
    assert [f.option_count for f in source_fields(result.model_dump(mode="json"))] == [3, 2, 2, 2]


def test_duplicate_children_merge_and_full_swatch_catalog():
    children = [
        dict(
            id=i + 2,
            parent_id=1,
            name="Choose Skin Color",
            options=[dict(name=f"Tone {n}") for n in range(4)],
        )
        for i in range(2)
    ]
    result = parse(children)
    assert len(result.fields) == 1 and result.fields[0].key == "hair"
    assert len(result.fields[0].options) == 4
    for child in children:
        child["options"] = [dict(name=f"Style {n}") for n in range(80)]
    assert len(parse(children).fields[0].options) == 80


def test_variant_word_does_not_strip_style_substrings():
    result = parse(
        [
            dict(id=2, parent_id=1, name="Red", options=[dict(name="Red Layered")]),
            dict(id=3, parent_id=1, name="Blond", options=[dict(name="Blond_Layered")]),
        ]
    )
    assert [option.label_raw for option in result.fields[1].options] == ["Red Layered"]
    assert [option.label_raw for option in result.fields[2].options] == ["Blond_Layered"]
