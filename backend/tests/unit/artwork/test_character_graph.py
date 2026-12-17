"""SYNTHETIC character plans over the existing frozen plan format."""

from test_planner import make_plan

from app.artwork.character_graph import arrange_layers
from app.artwork.contracts import LayerSpecV1, PromptSetDraftV1
from app.artwork.task_graph import compile_task_graph, generation_keys


def character_plan():
    plan = make_plan()
    box = dict(x=10, y=10, w=150, h=150)
    plan.layers = [
        LayerSpecV1(
            id="character",
            order=1,
            type="image",
            label="Original Character",
            framing="box",
            box=box,
            role="base_character",
        ),
        LayerSpecV1(
            id="skin",
            order=2,
            type="choice",
            label="Skin Tone",
            framing="box",
            box=box,
            role="part_skin",
            default="warm",
            options=[
                dict(key="warm", label="Warm", derivation="master"),
                dict(key="deep", label="Deep", derivation="recolor", color_hex="#704020"),
            ],
        ),
        LayerSpecV1(
            id="hair",
            order=3,
            type="choice",
            label="Hair",
            framing="box",
            box=box,
            role="part_hair",
            default="bob",
            options=[
                dict(key="bob", label="Bob", derivation="master"),
                dict(
                    key="braid",
                    label="Braid",
                    derivation="generate",
                    prompt_intent="Give her a side braid",
                ),
                dict(key="bob-red", label="Red Bob", derivation="recolor", color_hex="#a04020"),
                dict(key="braid-red", label="Red Braid", derivation="recolor", color_hex="#a04020"),
            ],
        ),
    ]
    return plan


def test_character_graph_probes_extraction_references_and_recolors():
    plan = character_plan()
    prompts = PromptSetDraftV1(
        prompts=[
            dict(task_key=k, prompt="Original SYNTHETIC character part")
            for k in generation_keys(plan)
        ]
    )
    graph = compile_task_graph(plan, prompts)
    tasks = {t.task_key: t for t in graph.tasks}
    # The drawn character is a text generation; the base used by every part is that
    # character made bald, so new hair never shows the old fringe.
    assert tasks["base-character-draft"].reference_task_keys == []
    assert tasks["base-character-master"].reference_task_keys == ["base-character-draft"]
    assert "bald" in tasks["base-character-master"].prompt.prompt
    assert tasks["hair-region"].operation == "region_layer"
    assert tasks["hair-region"].params["empty"] is True
    assert "probe-hair" not in tasks
    assert tasks["skin-region"].operation == "region_mask"
    assert tasks["skin-region"].depends_on == ["base-character-master", "probe-skin"]
    assert tasks["skin-region"].provider == "cpu"
    assert tasks["skin-region"].budget_units == 0
    assert tasks["base-character-cutout"].operation == "base_cutout"
    assert tasks["skin-region"].output_role == "skin_region"
    assert tasks["hair-braid-extract"].operation == "extract_overlay"
    assert tasks["hair-braid"].depends_on == ["hair-braid-extract"]
    assert tasks["hair-braid-red"].depends_on == ["hair-braid"]
    assert tasks["hair-bob-red"].depends_on == ["hair-bob"]
    assert all(
        t.output_box == tasks["base-character-normalize"].output_box
        for t in graph.tasks
        if t.operation == "normalize"
    )
    for task in graph.tasks:
        if task.operation == "generate" and task.task_key not in {
            "base-character-master",
            "base-character-draft",
        }:
            # Part edits reference the base; a hairstyle probe references its own edit.
            expected = [task.params.get("probe_of") or "base-character-master"]
            assert task.reference_task_keys == expected
            if task.params.get("probe_of"):
                assert task.task_key.endswith("-probe")
                assert task.params["probe_of"].endswith("-master")
            assert "Change ONLY" in task.prompt.prompt
            assert "reserved" not in task.prompt.prompt and "composition" not in task.prompt.prompt
    assert "Original SYNTHETIC character part" in tasks["hair-braid-master"].prompt.prompt


def test_character_stack_repairs_boxes_and_keeps_noncharacters_unchanged():
    plan = character_plan()
    layers = list(reversed(plan.layers))
    layers[0] = layers[0].model_copy(update={"box": None, "framing": "canvas"})
    arranged = arrange_layers(layers)
    assert [layer.role for layer in arranged] == ["base_character", "part_skin", "part_hair"]
    assert all(layer.box == arranged[0].box for layer in arranged)
    original = make_plan().layers
    assert arrange_layers(original) is original


def test_character_graph_is_lenient_with_too_many_options_and_wide_hair_zone():
    plan = character_plan()
    hair = plan.layers[2]
    extra = [
        dict(key=f"style-{i}", label=f"Style {i}", derivation="generate", prompt_intent="A style")
        for i in range(14)
    ]
    plan.layers[2] = hair.model_copy(
        update={"options": [hair.options[0], *[type(hair.options[0])(**o) for o in extra]]}
    )
    keys = generation_keys(plan)
    prompts = PromptSetDraftV1(
        prompts=[dict(task_key=k, prompt="Original SYNTHETIC character part") for k in keys]
    )
    graph = compile_task_graph(plan, prompts)  # no "cap exceeded" rejection
    extracts = [t for t in graph.tasks if t.operation == "extract_overlay" and t.layer_id == "hair"]
    assert len(extracts) == 6  # owner cap: at most 6 drawn hairstyles
    zone = extracts[0].params["zone_box_normalized"]
    assert zone["y"] == 0 and zone["h"] >= 0.7 and zone["w"] >= 0.9


def test_eyes_are_a_recolored_region_and_none_is_an_empty_layer():
    plan = character_plan()
    box = dict(x=10, y=10, w=150, h=150)
    plan.layers += [
        LayerSpecV1(
            id="eyes",
            order=4,
            type="choice",
            label="Eyes",
            framing="box",
            box=box,
            role="part_eyes",
            default="brown",
            options=[
                dict(key="brown", label="Brown", derivation="master"),
                dict(key="blue", label="Blue", derivation="generate", prompt_intent="blue eyes"),
            ],
        ),
        LayerSpecV1(
            id="glasses",
            order=5,
            type="choice",
            label="Glasses",
            framing="box",
            box=box,
            role="part_glasses",
            default="none",
            options=[
                dict(key="none", label="No Glasses", derivation="master"),
                dict(key="round", label="Round", derivation="generate", prompt_intent="round"),
            ],
        ),
    ]
    keys = generation_keys(plan)
    assert "eyes-master" not in keys and "glasses-master" not in keys
    prompts = PromptSetDraftV1(
        prompts=[dict(task_key=k, prompt="Original SYNTHETIC character part") for k in keys]
    )
    tasks = {t.task_key: t for t in compile_task_graph(plan, prompts).tasks}
    assert tasks["probe-eyes"].operation == "generate"
    assert tasks["eyes-region-layer"].depends_on == ["base-character-master", "eyes-region"]
    assert tasks["eyes-blue"].operation == "recolor" and tasks["eyes-blue"].params["color_hex"]
    assert tasks["glasses-none-empty"].params["empty"] is True
    assert tasks["glasses-round-master"].operation == "generate"


def test_colour_only_hair_layer_gets_real_hairstyles():
    from app.artwork.character_graph import HAIRSTYLES, ensure_hair_styles

    layer = LayerSpecV1(
        id="hair",
        order=3,
        type="choice",
        label="Hair",
        framing="box",
        box=dict(x=10, y=10, w=150, h=150),
        role="part_hair",
        default="blond",
        options=[
            dict(key="blond", label="Blond", derivation="master", color_hex="#f0e68c"),
            dict(key="black", label="Black", derivation="recolor", color_hex="#111111"),
        ],
    )
    out = ensure_hair_styles(layer)
    shapes = [o for o in out.options if o.derivation in {"master", "generate"}]
    assert len(shapes) == len(HAIRSTYLES["neutral"]) >= 8
    assert any(o.key == "buzz-black" and o.derivation == "recolor" for o in out.options)
    assert out.default == HAIRSTYLES["neutral"][0][0]


def test_each_hairstyle_gets_its_own_green_probe_mask():
    plan = character_plan()
    keys = generation_keys(plan)
    prompts = PromptSetDraftV1(
        prompts=[dict(task_key=k, prompt="Original SYNTHETIC character part") for k in keys]
    )
    tasks = {t.task_key: t for t in compile_task_graph(plan, prompts).tasks}
    extracts = [t for t in tasks.values() if t.operation == "extract_overlay"]
    hair = [t for t in extracts if t.params["part_kind"] == "hair"]
    assert hair
    for extract in hair:
        mask = extract.depends_on[-1]
        assert mask.endswith("-mask") and tasks[mask].operation == "region_mask"
        probe = tasks[mask].depends_on[1]
        assert tasks[probe].reference_task_keys == [extract.params["regenerate_task_key"]]
        assert extract.params["part_mask"] == "new"
        assert extract.params["regenerate_also"] == [probe, mask]


def test_hair_library_follows_the_recipient_and_prompts_are_neutral():
    from app.artwork.character_graph import audience_kind, ensure_hair_styles

    assert audience_kind("Dad Gifts for Men") == "masculine"
    assert audience_kind("knitting gifts for women") == "feminine"
    assert audience_kind("family") == "neutral"
    layer = LayerSpecV1(
        id="hair",
        order=3,
        type="choice",
        label="Hair",
        framing="box",
        box=dict(x=10, y=10, w=150, h=150),
        role="part_hair",
        default="brown",
        options=[dict(key="brown", label="Brown", derivation="master", color_hex="#6b4423")],
    )
    men = ensure_hair_styles(layer, "husband")
    assert any(o.key == "buzz" for o in men.options)
    assert all("her " not in (o.prompt_intent or "") for o in men.options)


def test_hair_colours_drawn_as_separate_options_become_recolors():
    from app.artwork.character_graph import ensure_hair_styles

    layer = LayerSpecV1(
        id="hair",
        order=3,
        type="choice",
        label="Hair",
        framing="box",
        box=dict(x=10, y=10, w=150, h=150),
        role="part_hair",
        default="blond",
        options=[dict(key="blond", label="Blond", derivation="master")]
        + [
            dict(key=k, label=k.title(), derivation="generate", prompt_intent=k + " hair")
            for k in ("brown", "black", "light-brown", "red", "gray")
        ],
    )
    out = ensure_hair_styles(layer, "gifts for women")
    shapes = [o for o in out.options if o.derivation in {"master", "generate"}]
    assert len(shapes) == 10
    assert any(o.key == "pixie-black" and o.derivation == "recolor" for o in out.options)


def test_part_edit_prompt_is_the_reviewed_gemini_draft_not_the_plan_concept():
    plan = character_plan()
    keys = generation_keys(plan)
    prompts = PromptSetDraftV1(
        prompts=[dict(task_key=k, prompt=f"repaired draft for {k}") for k in keys]
    )
    graph = compile_task_graph(plan, prompts, [])
    braid = next(t for t in graph.tasks if t.params.get("edit_part") and "braid" in t.task_key)
    assert "repaired draft for" in braid.prompt.prompt
    assert "side braid" not in braid.prompt.prompt


def test_drawn_options_are_trimmed_with_their_colours_and_reviewed():
    from app.artwork.character_graph import trim_part_options

    plan = character_plan()
    hair = plan.layers[2]
    option = type(hair.options[0])
    styles = [
        option(key=f"s{i}", label=f"S{i}", derivation="generate", prompt_intent="A style")
        for i in range(8)
    ]
    colours = [
        option(key="s1-red", label="S1 Red", derivation="recolor", color_hex="#aa0000"),
        option(key="s7-red", label="S7 Red", derivation="recolor", color_hex="#aa0000"),
    ]
    layer = hair.model_copy(update={"options": [hair.options[0], *styles, *colours]})
    trimmed = trim_part_options(layer)
    keys = [o.key for o in trimmed.options]
    assert "s1-red" in keys and "s7-red" not in keys and "s7" not in keys
    assert len([o for o in trimmed.options if o.derivation != "recolor"]) == 6
    plan.layers[2] = layer
    keys = generation_keys(plan)
    prompts = PromptSetDraftV1(
        prompts=[dict(task_key=k, prompt="Original SYNTHETIC character part") for k in keys]
    )
    graph = compile_task_graph(plan, prompts)
    normalizes = [
        t for t in graph.tasks if t.operation == "normalize" and t.params.get("part_review_of")
    ]
    assert normalizes and all(t.max_attempts == 3 for t in normalizes)
    assert all(t.params["regenerate_task_key"].endswith("-master") for t in normalizes)
