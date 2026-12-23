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


def compiled(plan, text="Original SYNTHETIC character part"):
    prompts = PromptSetDraftV1(
        prompts=[dict(task_key=k, prompt=text) for k in generation_keys(plan)]
    )
    return {t.task_key: t for t in compile_task_graph(plan, prompts).tasks}


def test_character_graph_separates_with_muse_and_never_cuts_by_pixel_difference():
    tasks = compiled(character_plan())
    operations = {t.operation for t in tasks.values()}
    assert not operations & {"region_mask", "base_cutout", "extract_overlay"}
    assert not [k for k in tasks if k.startswith("probe-") or k.endswith(("-probe", "-mask"))]
    assert "hair-region" not in tasks and "base-character-cutout" not in tasks
    # The drawn character is a text generation; the base used by every part is that
    # character made bald, so new hair never shows the old fringe.
    assert tasks["base-character-draft"].reference_task_keys == []
    assert tasks["base-character-master"].reference_task_keys == ["base-character-draft"]
    assert "bald" in tasks["base-character-master"].prompt.prompt
    # The base character: Muse separates it, code lifts it (the asset consumers expect).
    separate = tasks["base-character-separate"]
    assert separate.operation == "generate" and separate.provider == "muse"
    assert separate.reference_task_keys == ["base-character-master"]
    assert "flat pure #00FF00 green" in separate.prompt.prompt
    base = tasks["base-character-normalize"]
    assert base.operation == "separate_layer"
    assert base.input_task_keys == ["base-character-separate", "base-character-master"]
    assert base.params["shadow"] is False and "register_to" not in base.params
    assert base.params["regenerate_task_key"] == "base-character-separate"
    assert base.output_role == "asset" and base.layer_id == "character"
    # A drawn option: its master edit, Muse keeps only that part, code lifts and registers
    # it onto the base, then Gemini reviews it before the asset normalize.
    master = tasks["hair-braid-master"]
    assert master.reference_task_keys == ["base-character-master"]
    separate = tasks["hair-braid-separate"]
    assert separate.reference_task_keys == ["hair-braid-master"]
    assert "keep only the hair (Braid)" in separate.prompt.prompt
    assert separate.params["key_hex"] == "#00FF00" and separate.output_role == "separated"
    layer = tasks["hair-braid-layer"]
    assert layer.operation == "separate_layer"
    assert layer.input_task_keys == [
        "hair-braid-separate",
        "hair-braid-master",
        "base-character-master",
    ]
    assert layer.params["register_to"] == "base-character-master"
    assert layer.params["shadow"] is False
    assert layer.params["regenerate_task_key"] == "hair-braid-separate"
    asset = tasks["hair-braid"]
    assert asset.operation == "normalize" and asset.depends_on == ["hair-braid-layer"]
    assert asset.params["part_review_of"] == "hair-braid-layer"
    assert asset.params["regenerate_task_key"] == "hair-braid-master"
    assert asset.params["regenerate_also"] == ["hair-braid-separate", "hair-braid-layer"]
    assert tasks["hair-braid-red"].depends_on == ["hair-braid"]
    assert tasks["hair-bob-red"].depends_on == ["hair-bob"]
    # The master option of a layer is named like the others.
    assert tasks["hair-bob-separate"].reference_task_keys == ["hair-master"]
    assert tasks["hair-bob-layer"].input_task_keys[1] == "hair-master"
    # Skin: one separated region, colours are recolors of it.
    skin = tasks["skin-region-separate"]
    assert skin.reference_task_keys == ["base-character-master"]
    assert "keep only the visible face, ears, neck and hands" in skin.prompt.prompt
    warm = tasks["skin-warm"]
    assert warm.operation == "separate_layer"
    assert warm.input_task_keys == ["skin-region-separate", "base-character-master"]
    assert tasks["skin-deep"].operation == "recolor" and tasks["skin-deep"].depends_on == [
        "skin-warm"
    ]
    assert all(
        t.output_box == base.output_box for t in tasks.values() if t.operation == "normalize"
    )
    for task in tasks.values():
        if task.operation == "generate" and task.params.get("edit_part"):
            # Part edits reference the base (the bald step references the drawn draft).
            expected = [task.params.get("probe_of") or "base-character-master"]
            assert task.reference_task_keys == expected
            assert "Change ONLY" in task.prompt.prompt
            assert "reserved" not in task.prompt.prompt and "composition" not in task.prompt.prompt
    assert "Original SYNTHETIC character part" in tasks["hair-braid-master"].prompt.prompt
    # Separation edits use the fixed prompt, never a Gemini draft.
    assert "Original SYNTHETIC" not in tasks["hair-braid-separate"].prompt.prompt
    assert not any(k.endswith("-separate") for k in generation_keys(character_plan()))


def test_separation_key_follows_the_palette():
    plan = character_plan()
    plan.art_direction.palette = ["#22aa44", "#33cc55", "#118833"]
    tasks = compiled(plan)
    assert tasks["base-character-separate"].params["key_hex"] == "#FF00FF"
    assert tasks["hair-braid-layer"].params["key_hex"] == "#FF00FF"


def test_character_stack_repairs_boxes_and_keeps_noncharacters_unchanged():
    plan = character_plan()
    layers = list(reversed(plan.layers))
    layers[0] = layers[0].model_copy(update={"box": None, "framing": "canvas"})
    arranged = arrange_layers(layers)
    assert [layer.role for layer in arranged] == ["base_character", "part_skin", "part_hair"]
    assert all(layer.box == arranged[0].box for layer in arranged)
    original = make_plan().layers
    assert arrange_layers(original) is original


def test_character_graph_is_lenient_with_too_many_options():
    plan = character_plan()
    hair = plan.layers[2]
    extra = [
        dict(key=f"style-{i}", label=f"Style {i}", derivation="generate", prompt_intent="A style")
        for i in range(14)
    ]
    plan.layers[2] = hair.model_copy(
        update={"options": [hair.options[0], *[type(hair.options[0])(**o) for o in extra]]}
    )
    tasks = compiled(plan)  # no "cap exceeded" rejection
    layers = [t for t in tasks.values() if t.operation == "separate_layer" and t.layer_id == "hair"]
    assert len(layers) == 6  # owner cap: at most 6 drawn hairstyles
    assert len([k for k in tasks if k.startswith("hair-") and k.endswith("-separate")]) == 6


def test_region_colours_without_a_hex_are_dropped_and_none_is_an_empty_layer():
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
                dict(key="blue", label="Blue", derivation="recolor", color_hex="#2e6db4"),
                dict(key="green", label="Green", derivation="recolor"),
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
    tasks = compiled(plan)
    assert tasks["eyes-region-separate"].reference_task_keys == ["base-character-master"]
    assert tasks["eyes-brown"].operation == "separate_layer"
    assert tasks["eyes-blue"].operation == "recolor" and tasks["eyes-blue"].params["color_hex"]
    assert "eyes-green" not in tasks  # no colour was given: dropped, never invented
    assert tasks["glasses-none-empty"].params["empty"] is True
    assert tasks["glasses-none"].depends_on == ["glasses-none-empty"]
    assert tasks["glasses-round-master"].operation == "generate"
    assert tasks["glasses-round-separate"].reference_task_keys == ["glasses-round-master"]
    assert "keep only the glasses (Round)" in tasks["glasses-round-separate"].prompt.prompt


def test_hair_layer_without_enough_styles_is_not_padded_with_a_built_in_library():
    plan = character_plan()
    plan.layers[2] = plan.layers[2].model_copy(
        update={"options": [plan.layers[2].options[0]], "default": "bob"}
    )
    tasks = compiled(plan)
    assert [k for k in tasks if k.startswith("hair-") and k.endswith("-separate")] == [
        "hair-bob-separate"
    ]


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
    assert all(
        t.params["regenerate_also"] == [t.task_key + "-separate", t.params["part_review_of"]]
        for t in normalizes
    )
