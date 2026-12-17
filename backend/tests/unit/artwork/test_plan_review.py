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
    top = {**layer("top", "part_top", shapes), "source_field": "top_style"}
    good = draft(layer("base", "base_character", [], type="image"), top)
    assert review_draft(good, fields) == []
    no_base = draft(top)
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


def test_option_cap_trims_choice_layers_and_keeps_master_and_default():
    from app.artwork.layer_planner import cap_options

    plan = draft(
        layer("base", "base_character", [], type="image"),
        layer("hair", "part_hair", [opt(f"h{i}") for i in range(6)]),
        layer(
            "eyes",
            "part_eyes",
            [opt("e0", "master"), *(opt(f"e{i}", "recolor", "#112233") for i in range(1, 5))],
        ),
    )
    same, none = cap_options(plan, 0)
    assert same is plan and none == []
    capped, warnings = cap_options(plan, 3)
    by_id = {item.id: item for item in capped.layers}
    assert [o.key for o in by_id["hair"].options] == ["h0", "h1", "h2"]
    assert len(by_id["eyes"].options) == 3 and by_id["eyes"].default == "e0"
    assert len(warnings) == 2 and all(w.startswith("options_capped:") for w in warnings)
    assert warnings[0] in capped.notes


def test_option_cap_drops_flagged_options_first_and_records_dropped():
    from app.artwork.layer_planner import cap_options

    plan = draft(layer("hair", "part_hair", [opt(f"h{i}") for i in range(5)]))
    capped, warnings = cap_options(plan, 3, {("hair", "h1")})
    keys = [o.key for o in capped.layers[0].options]
    # h0 is the default and always kept; flagged h1 is dropped before passed h4.
    assert keys == ["h0", "h2", "h3"]
    assert "dropped=h1,h4" in warnings[0]


def full(id, role, framing="canvas", box=None):
    item = layer(id, role, [opt("a", "master")])
    item["framing"] = framing
    item["box"] = box
    return item


def test_full_canvas_layers_hide_each_other():
    issues = review_draft(draft(full("emblem", "emblem"), full("letter", "initial")), [])
    assert any(i.startswith("layers_hide_each_other") and "design_choice" in i for i in issues)
    nearly = dict(x=0.0, y=0.0, w=0.98, h=0.97)
    issues = review_draft(draft(full("a", "x", "box", nearly), full("b", "y", "box", nearly)), [])
    assert any(i.startswith("layers_hide_each_other") for i in issues)


def test_overlays_backgrounds_and_boxed_layers_are_fine():
    boxed = full("mark", "mark", "box", dict(x=0.3, y=0.3, w=0.3, h=0.3))
    assert not any(
        i.startswith("layers_hide_each_other")
        for i in review_draft(
            draft(
                full("bg", "background"),
                full("frame", "frame_overlay"),
                full("art", "design_choice"),
                boxed,
            ),
            [],
        )
    )
    assert not any(
        i.startswith("layers_hide_each_other")
        for i in review_draft(draft(full("art", "design_choice"), boxed), [])
    )


def test_choices_in_the_same_spot_must_merge_or_separate():
    spot = dict(x=0.35, y=0.3, w=0.3, h=0.3)
    issues = review_draft(
        draft(full("icon", "icon", "box", spot), full("initial", "initial", "box", spot)), []
    )
    assert any(i.startswith("choices_share_spot") and "design_choice" in i for i in issues)
    apart = dict(x=0.35, y=0.7, w=0.3, h=0.2)
    issues = review_draft(
        draft(full("icon", "icon", "box", spot), full("initial", "initial", "box", apart)), []
    )
    assert not any(i.startswith("choices_share_spot") for i in issues)


def test_every_idea_field_needs_a_layer_or_a_declared_variant():
    art = {**layer("crest", "main_graphic", [], type="image"), "source_field": None}
    name = {**layer("name", "personalization", [], type="text"), "source_field": "buyer_name"}
    plan = draft(art, name)
    fields = ["material_colour", "initial", "buyer_name"]
    issues = review_draft(plan, [], idea_fields=fields)
    assert issues and issues[0].startswith("field_unmapped")
    assert "material_colour, initial" in issues[0]
    initial = {**layer("initial", "personalization", [], type="text"), "source_field": "initial"}
    covered = LayerPlanDraftV1(
        concept_title="SYNTHETIC",
        art_direction=ART,
        layers=[art, name, initial],
        product_variant_fields=["material_colour"],
    )
    assert review_draft(covered, [], idea_fields=fields) == []


def test_coverage_uses_the_real_product_fields_and_shape_target_respects_the_cap():
    fields = [
        SourceFieldV1(key="pick_icon", type="select", option_count=6),
        SourceFieldV1(key="pick_icon", type="select", option_count=6),  # crawled twice
        SourceFieldV1(key="bg_2", type="unknown", option_count=0),  # hidden helper
        SourceFieldV1(key="buyer_name", type="text", option_count=0),
    ]
    icons = [opt("i0", "master"), opt("i1"), opt("i2")]
    icon = {**layer("icon", "design_choice", icons), "source_field": "pick_icon"}
    plan = draft(icon)
    issues = review_draft(plan, fields, idea_fields=["something_else"], max_options=3)
    assert len(issues) == 1 and issues[0].startswith(
        "field_unmapped: personalization fields buyer_name "
    )
    name = {**layer("name", "personalization", [], type="text"), "source_field": "buyer_name"}
    assert review_draft(draft(icon, name), fields, max_options=3) == []
    # without the cap, 3 drawn options are too few for a 6-shape source field
    assert any(
        i.startswith("shape_field_underused") for i in review_draft(draft(icon, name), fields)
    )


def test_every_person_in_the_base_gets_their_own_drawn_parts():
    hair = [opt("bob", "master"), opt("curly")]
    one_hair = draft(
        layer("base", "base_character", [], type="image"),
        layer("hair_person_1", "part_hair", hair),
        layer("skin", "part_skin", [opt("light", "master"), opt("dark", "recolor", "#5a3a2a")]),
    )
    assert not any("parts_not_per_person" in i for i in review_draft(one_hair, []))
    two_people = LayerPlanDraftV1.model_validate({**one_hair.model_dump(), "characters_in_base": 2})
    issues = review_draft(two_people, [])
    assert any("parts_not_per_person" in i and "part_hair" in i for i in issues)
    # Skin may be shared by everyone; two hair layers satisfy two people.
    both = LayerPlanDraftV1.model_validate(
        {
            **two_people.model_dump(),
            "layers": [
                *two_people.model_dump()["layers"],
                layer("hair_person_2", "part_hair", hair),
            ],
        }
    )
    assert not any("parts_not_per_person" in i for i in review_draft(both, []))


def test_background_under_a_whole_design_choice_is_flagged():
    issues = review_draft(draft(full("bg", "background"), full("art", "personalization")), [])
    assert any(i.startswith("background_hidden: layer bg") for i in issues)
    # A background under transparent overlays or boxed marks stays visible.
    boxed = full("mark", "mark", "box", dict(x=0.3, y=0.3, w=0.3, h=0.3))
    issues = review_draft(draft(full("bg", "background"), full("f", "frame_overlay"), boxed), [])
    assert not any(i.startswith("background_hidden") for i in issues)


def test_swapped_subject_must_be_its_own_large_layer_and_colours_are_recolors():
    scene = full("scene", "scene")
    small = layer("pet", "subject_choice", [opt("golden", "master"), opt("tabby")])
    small["box"] = dict(x=0.4, y=0.7, w=0.2, h=0.2)
    issues = review_draft(draft(scene, small), [], modules=["subject_choice", "text"])
    assert any(i.startswith("subject_too_small") for i in issues)
    big = {**small, "box": dict(x=0.2, y=0.35, w=0.6, h=0.5)}
    issues = review_draft(draft(scene, big), [], modules=["subject_choice", "text"])
    assert not any(i.startswith("subject_") for i in issues)
    assert any(
        i.startswith("subject_missing")
        for i in review_draft(draft(scene), [], modules=["subject_choice"])
    )
    colour = layer("theme", "design", [opt("violet", "master"), opt("amber"), opt("teal")])
    colour["source_field"] = "choose_design_color"
    fields = [SourceFieldV1(key="choose_design_color", type="image_choice", option_count=5)]
    assert any(i.startswith("colour_only_generate") for i in review_draft(draft(colour), fields))


def test_a_swapped_subject_needs_no_box_but_needs_a_scene():
    scene = full("scene", "scene")
    pet = layer("pet", "subject_choice", [opt("golden", "master"), opt("tabby")])
    pet["framing"], pet["box"] = "canvas", None
    issues = review_draft(draft(scene, pet), [], modules=["subject_choice", "text"])
    assert not any(i.startswith("subject_") for i in issues)
    assert not any(i.startswith("layers_hide_each_other") for i in issues)
    issues = review_draft(draft(pet), [], modules=["subject_choice"])
    assert any(i.startswith("subject_scene_missing") for i in issues)


def test_a_layer_for_a_branch_list_covers_its_folded_field():
    pet = layer("pet", "subject_choice", [opt("golden", "master")])
    pet["source_field"] = "choose_dog_breed"
    fields = [
        SourceFieldV1(
            key="choose_pet", type="select", option_count=1177, nested_keys=["choose_dog_breed"]
        )
    ]
    assert not any(i.startswith("field_unmapped") for i in review_draft(draft(pet), fields))


def test_typed_fields_are_never_product_variants_and_a_subject_sits_on_its_scene():
    name = layer("name", "name", [], type="text")
    name["source_field"] = "enter_name"
    plan = draft(name).model_copy(update={"product_variant_fields": ["enter_year"]})
    fields = [
        SourceFieldV1(key="enter_name", type="text", option_count=0),
        SourceFieldV1(key="enter_year", type="text", option_count=0),
    ]
    assert any("enter_year" in i for i in review_draft(plan, fields) if "unmapped" in i)
    scene = full("scene", "design_choice", "box", dict(x=0.0, y=0.0, w=1.0, h=1.0))
    pet = layer("pet", "subject_choice", [opt("golden", "master"), opt("tabby")])
    pet["box"] = dict(x=0.2, y=0.35, w=0.6, h=0.5)
    issues = review_draft(draft(scene, pet), [], modules=["subject_choice"])
    assert not any(i.startswith("choices_share_spot") for i in issues)


def test_picked_phrases_are_text_with_presets_not_drawn_choices():
    from app.artwork.contracts import DraftLayerV1

    quote = layer(
        "quote",
        "quote",
        [opt("a", "master"), opt("b"), opt("c")],
    )
    quote["options"] = [
        dict(o, label=label)
        for o, label in zip(
            quote["options"],
            ["Home Is Where You Are", "First Christmas Here Together", "Warm Paws Warm Hearts"],
            strict=True,
        )
    ]
    quote["source_field"] = "choose_quote"
    fields = [SourceFieldV1(key="choose_quote", type="radio", option_count=4)]
    assert any(i.startswith("phrase_choice_drawn") for i in review_draft(draft(quote), fields))
    text = DraftLayerV1.model_validate(
        dict(
            id="quote",
            type="text",
            label="Quote",
            role="quote",
            framing="box",
            box=dict(x=0.1, y=0.8, w=0.8, h=0.08),
            presets=[" Home Is Where You Are ", "Warm Paws Warm Hearts", "warm paws warm hearts"],
            max_length=8,
            source_field="choose_quote",
        )
    )
    assert text.presets == ["Home Is Where You Are", "Warm Paws Warm Hearts"]
    assert text.sample_text == "Home Is Where You Are" and text.max_length == 21
    plan = draft(text.model_dump())
    issues = review_draft(plan, fields)
    assert not any(i.startswith(("phrase_choice_drawn", "field_unmapped")) for i in issues)
    # Only text layers carry presets.
    assert DraftLayerV1.model_validate({**quote, "presets": ["x y"]}).presets == []
