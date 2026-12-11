"""SYNTHETIC plan drafts: the review is general, driven by the source structure only."""

from app.artwork.contracts import LayerPlanDraftV1
from app.artwork.plan_review import review_draft
from app.creative.context import SourceFieldV1

ART = dict(style="flat", palette=["#112233"], lighting="soft", motifs=["m"])


def layer(id, role, options, type="choice"):
    return dict(
        id=id,
        type=type,
        label=id.title(),
        role=role,
        framing="box",
        box=dict(x=0.1, y=0.1, w=0.5, h=0.5),
        options=options,
        default=options[0]["key"] if options else None,
    )


def opt(key, derivation="generate", color_hex=None):
    return dict(key=key, label=key.title(), derivation=derivation, color_hex=color_hex)


def draft(*layers):
    return LayerPlanDraftV1(concept_title="SYNTHETIC", art_direction=ART, layers=list(layers))


def test_colours_drawn_as_shapes_and_missing_shapes_are_reported():
    fields = [
        SourceFieldV1(key="hair_style", type="image_choice", option_count=45),
        SourceFieldV1(key="hair_variant", type="image_choice", option_count=6),
    ]
    plan = draft(
        layer("base", "base_character", [], type="image"),
        layer(
            "hair",
            "part_hair",
            [opt("blond", "master"), opt("brown"), opt("black"), opt("light-brown")],
        ),
    )
    issues = review_draft(plan, fields)
    assert any(i.startswith("shape_field_underused: source field hair_style") for i in issues)
    assert any(i.startswith("colours_drawn: layer hair") for i in issues)


def test_good_plan_has_no_issues_and_parts_need_a_base():
    fields = [SourceFieldV1(key="top_style", type="image_choice", option_count=8)]
    shapes = [opt("s0", "master")] + [opt(f"s{i}") for i in range(1, 8)]
    good = draft(
        layer("base", "base_character", [], type="image"), layer("top", "part_top", shapes)
    )
    assert review_draft(good, fields) == []
    no_base = draft(layer("top", "part_top", shapes))
    assert review_draft(no_base, fields)[0].startswith("part_without_base")


def test_skin_must_be_recolors_but_eye_shapes_may_be_drawn():
    plan = draft(
        layer("base", "base_character", [], type="image"),
        layer("skin", "part_skin", [opt("fair", "master"), opt("tan")]),
        layer("eyes", "part_eyes", [opt("open", "master"), opt("wink"), opt("closed")]),
    )
    assert review_draft(plan, []) == [
        "region_colour_drawn: layer skin changes only colour; use one master and recolor "
        "options with color_hex, no generate"
    ]


def test_letter_choices_become_text():
    letters = [opt("a", "master")] + [opt(c) for c in "bcdef"]
    for o in letters:
        o["label"] = o["key"].upper()
    plan = draft(layer("letter", "monogram", letters))
    assert review_draft(plan, [])[0].startswith("glyphs_drawn: layer letter")
