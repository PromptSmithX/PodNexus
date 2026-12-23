import pytest
from test_planner import make_plan

from app.artwork.contracts import PromptSetDraftV1, TaskGraphV1
from app.artwork.task_graph import compile_task_graph, validate_task_graph


def prompts():
    return PromptSetDraftV1(
        prompts=[
            {
                "task_key": "bg-master",
                "prompt": "Original botanical border with empty central area.",
            }
        ]
    )


def test_cpu_tasks_never_use_muse_and_choices_share_one_master():
    plan = make_plan()
    graph = compile_task_graph(plan, prompts())
    # one drawing plus the edit that erases its sample lettering
    assert sum(task.provider == "muse" for task in graph.tasks) == 2
    assert sum(task.operation == "recolor" for task in graph.tasks) == 3
    assert all(
        task.provider == "cpu" and task.budget_units == 0
        for task in graph.tasks
        if task.operation in {"mask", "recolor", "layout_only"}
    )
    assert (
        next(task for task in graph.tasks if task.task_key == "bg-normalize").option_key == "sage"
    )
    assert graph.topological_order()[-1] == "export"


@pytest.mark.parametrize(
    "mutation,diagnostic",
    [
        ("cycle", "cycle"),
        ("missing", "missing dependency"),
        ("duplicate", "duplicate output"),
        ("unknown", "unknown plan layer"),
    ],
)
def test_graph_rejects_invalid_edges_and_outputs(mutation, diagnostic):
    plan = make_plan()
    raw = compile_task_graph(plan, prompts()).model_dump(mode="json")
    if mutation == "cycle":
        raw["tasks"][0]["depends_on"] = ["export"]
    elif mutation == "missing":
        raw["tasks"][0]["depends_on"] = ["absent"]
    elif mutation == "duplicate":
        extra = dict(raw["tasks"][0], task_key="another-master")
        raw["tasks"].append(extra)
    else:
        raw["tasks"][0]["layer_id"] = "missing-layer"
    with pytest.raises(ValueError, match=diagnostic):
        TaskGraphV1.model_validate(raw, context={"plan": plan})


def test_prompt_keys_are_exact():
    with pytest.raises(ValueError, match="generation_prompt_keys_mismatch"):
        compile_task_graph(make_plan(), PromptSetDraftV1(prompts=[]))


def test_unknown_option_and_missing_recolor_color_rejected():
    plan = make_plan()
    graph = compile_task_graph(plan, prompts())
    graph.tasks[1].option_key = "unlisted"
    with pytest.raises(ValueError, match="unknown plan option"):
        validate_task_graph(graph, plan)
    plan.layers[0].options[1].color_hex = None
    with pytest.raises(ValueError, match="recolor_requires_target_color"):
        compile_task_graph(plan, prompts())


def test_optional_overlay_has_white_prompt_and_cpu_cleanup():
    from app.artwork.contracts import LayerSpecV1

    plan = make_plan()
    plan.layers.append(
        LayerSpecV1(
            id="frame-overlay",
            order=5,
            type="image",
            label="Frame Overlay",
            role="frame_overlay",
            framing="canvas",
        )
    )
    drafts = prompts()
    drafts.prompts.append(drafts.prompts[0].model_copy(update={"task_key": "frame-master"}))
    graph = compile_task_graph(plan, drafts)
    frame = next(task for task in graph.tasks if task.task_key == "frame-master")
    assert "plain flat #FFFFFF background" in frame.prompt.prompt
    assert "middle central photo area calm and empty" in frame.prompt.prompt
    assert sum(task.provider == "muse" for task in graph.tasks) == 3
    assert (
        next(task for task in graph.tasks if task.task_key == "frame-clean").operation
        == "remove_bg"
    )
    assert next(task for task in graph.tasks if task.task_key == "frame-align").depends_on == [
        "frame-clean"
    ]


def test_source_images_become_references_after_the_guide_slot():
    plan = make_plan()
    ids = [f"00000000-0000-4000-8000-00000000000{n}" for n in range(1, 6)]
    graph = compile_task_graph(plan, prompts(), ids)
    sources = [t for t in graph.tasks if t.operation == "source_reference"]
    assert [t.task_key for t in sources] == ["source-ref-1", "source-ref-2", "source-ref-3"]
    assert all(t.output_role == "source_reference" and t.provider == "storage" for t in sources)
    master = next(t for t in graph.tasks if t.task_key == "bg-master")
    assert master.reference_task_keys[-3:] == [t.task_key for t in sources]
    assert len(master.reference_task_keys) <= 4
    assert master.params["source_reference"] is True
    assert "example products" in master.prompt.prompt
    plain = compile_task_graph(plan, prompts())
    assert not any(t.operation == "source_reference" for t in plain.tasks)
    assert (
        "source_reference" not in next(t for t in plain.tasks if t.task_key == "bg-master").params
    )


def _mockup_plan(**changes):
    from app.artwork.contracts import ProductMockupSpecV1

    plan = make_plan()
    data = {
        "usable": True,
        "photo_number": 2,
        "box": {"x": 300, "y": 300, "w": 300, "h": 200},
        "technique": "engraved",
        "color_hex": "#503020",
    } | changes
    plan.product_mockup = ProductMockupSpecV1.model_validate(data)
    return plan


def test_mockup_tasks_are_advisory_and_off_the_qa_path():
    from uuid import UUID

    plan = _mockup_plan()
    ids = [UUID(int=10), UUID(int=11)]
    graph = compile_task_graph(plan, prompts(), ids)
    tasks = {task.task_key: task for task in graph.tasks}
    crop, clean, compose = tasks["mockup-crop"], tasks["mockup-clean"], tasks["mockup-compose"]
    assert crop.params["product_image_id"] == str(ids[1])
    assert crop.output_role == "mockup_source" and crop.provider == "cpu"
    assert clean.provider == "muse" and clean.reference_task_keys == ["mockup-crop"]
    assert "BLANK, unprinted item" in clean.prompt.prompt and "engraved face" in clean.prompt.prompt
    assert compose.params["blank_review_of"] == "mockup-clean"
    assert compose.params["regenerate_task_key"] == "mockup-clean" and compose.max_attempts == 3
    assert clean.params["candidates"] == 1
    assert {"mockup-clean", "mockup-crop", "bg-normalize"} <= set(compose.depends_on)
    assert compose.output_role == "mockup" and compose.params["max_mockups"] == 6
    assert all(task.params.get("advisory") for task in (crop, clean, compose))
    mockup_keys = {"mockup-crop", "mockup-clean", "mockup-compose"}
    for key in ("compose-qa", "visual-qa", "export"):
        assert not mockup_keys & set(tasks[key].depends_on)
    # the extra Muse calls are the cleaning edit and the lettering erase
    assert sum(task.provider == "muse" for task in graph.tasks) == 3


@pytest.mark.parametrize(
    "changes,ids",
    [
        ({"usable": False, "box": None}, 2),
        ({"photo_number": 3}, 2),
        ({}, 0),
    ],
)
def test_no_mockup_tasks_without_usable_spec_and_photo(changes, ids):
    from uuid import UUID

    plan = _mockup_plan(**changes)
    graph = compile_task_graph(plan, prompts(), [UUID(int=20 + n) for n in range(ids)])
    assert not any(task.task_key.startswith("mockup-c") for task in graph.tasks)
    assert compile_task_graph(make_plan(), prompts()).tasks[-1].task_key == "export"


def test_drawn_images_are_checked_for_variant_sheets():
    graph = compile_task_graph(make_plan(), prompts())
    normalize = next(task for task in graph.tasks if task.task_key == "bg-normalize")
    assert (
        normalize.params["detect_sheet"] and normalize.params["regenerate_task_key"] == "bg-master"
    )
    assert normalize.max_attempts == 3


def test_main_art_is_lettered_then_erased_before_normalize():
    plan = make_plan()
    plan.layers = [
        layer.model_copy(update={"role": "design"}) if layer.id == "background" else layer
        for layer in plan.layers
    ]
    graph = compile_task_graph(plan, prompts())
    tasks = {task.task_key: task for task in graph.tasks}
    master, erase = tasks["bg-master"], tasks["bg-text-erase"]
    assert erase.provider == "muse" and erase.reference_task_keys == ["bg-master"]
    assert tasks["bg-normalize"].input_task_keys == ["bg-text-erase", "bg-master"]
    samples = master.params["design_text"]
    assert samples and all(item["text"] for item in samples)
    assert samples[0]["text"] in master.prompt.prompt
    assert "no text, letters or numbers" not in master.prompt.prompt
    assert all(zone["kind"] != "text" for zone in master.params["reserved_zones"])
    # A lone whole-canvas background is the design: it carries the lettering too.
    assert "bg-text-erase" in {t.task_key for t in compile_task_graph(make_plan(), prompts()).tasks}


def test_swapped_subject_is_drawn_in_the_scene_and_separated():
    from app.artwork.contracts import ChoiceOptionV1, LayerSpecV1
    from app.artwork.task_graph import generation_keys, text_carrier

    plan = make_plan()
    subject = LayerSpecV1(
        id="pet",
        order=2,
        type="choice",
        label="Pet",
        framing="canvas",
        role="subject_choice",
        options=[
            ChoiceOptionV1(key="golden", label="Golden Retriever", derivation="master"),
            ChoiceOptionV1(
                key="tabby",
                label="Tabby Cat",
                derivation="generate",
                prompt_intent="a sleepy striped cat curled up",
            ),
        ],
        default="golden",
    )
    plan.layers = [subject if layer.id == "photo" else layer for layer in plan.layers]
    plan.reserved_regions = [r for r in plan.reserved_regions if r.kind != "photo"]
    # The subject is drawn with code-made prompts: only the scene needs a draft.
    assert generation_keys(plan) == ["bg-master"]
    drafts = PromptSetDraftV1(prompts=[{"task_key": "bg-master", "prompt": "SYNTHETIC"}])
    graph = compile_task_graph(plan, drafts)
    tasks = {task.task_key: task for task in graph.tasks}
    assert text_carrier(plan) == "background"  # the scene carries the lettering
    scene = tasks["bg-master"]
    # The scene is drawn WITH the default subject, and no spot is left empty for it.
    assert scene.params["subject_in_scene"]["label"] == "Golden Retriever"
    assert "Golden Retriever" in scene.prompt.prompt
    assert "Leave the" not in scene.prompt.prompt and "isolated" not in scene.params
    assert not any(z.get("kind") == "subject" for z in scene.params["reserved_zones"])
    # master -> text-erase -> subject-erase; the scene asset is the empty scene.
    assert tasks["bg-text-erase"].reference_task_keys == ["bg-master"]
    erase = tasks["bg-subject-erase"]
    assert erase.reference_task_keys == ["bg-text-erase"]
    assert "Golden Retriever" in erase.prompt.prompt and erase.params["edit_mode"]
    normalize = tasks["bg-normalize"]
    assert normalize.input_task_keys == [
        "bg-subject-erase",
        "pet-golden-separate",
        "bg-text-erase",
        "bg-master",
    ]
    assert "pet-normalize" in normalize.depends_on
    # The master option is the scene itself; the other kind is an edit of the text-erased scene.
    master_sep = tasks["pet-golden-separate"]
    assert master_sep.provider == "muse" and master_sep.reference_task_keys == ["bg-text-erase"]
    assert master_sep.params["edit_mode"] and master_sep.params["key_hex"] == "#00FF00"
    assert "Golden Retriever" in master_sep.prompt.prompt and "#00FF00" in master_sep.prompt.prompt
    cut = tasks["pet-normalize"]
    assert cut.operation == "separate_layer" and cut.output_box.w == plan.canvas.width
    assert cut.input_task_keys == ["pet-golden-separate", "bg-text-erase"]
    assert cut.params["regenerate_task_key"] == "pet-golden-separate"
    assert "bg-normalize" in cut.params["regenerate_also"]
    swap = tasks["pet-tabby-master"]
    assert swap.reference_task_keys == ["bg-text-erase"] and swap.params["edit_mode"]
    assert "Golden Retriever" in swap.prompt.prompt and "Tabby Cat" in swap.prompt.prompt
    tabby_sep = tasks["pet-tabby-separate"]
    assert tabby_sep.reference_task_keys == ["pet-tabby-master"]
    assert "Tabby Cat" in tabby_sep.prompt.prompt
    # Separation names only the option label; the swap edit may use its concept.
    assert "sleepy" not in tabby_sep.prompt.prompt
    assert "sleepy" in swap.prompt.prompt
    assert tabby_sep.prompt.prompt_version == "subject-separate.v3"
    # A separation drawn again gets one firmer sentence (the executor appends it).
    assert "repaint" in tabby_sep.params["retry_suffix"]
    assert "Tabby Cat" in tabby_sep.params["retry_suffix"]
    tabby = tasks["pet-tabby"]
    assert tabby.operation == "separate_layer"
    assert tabby.input_task_keys == ["pet-tabby-separate", "pet-tabby-master"]
    assert tabby.params["regenerate_task_key"] == "pet-tabby-separate"
    assert not any(t.operation in {"remove_bg", "subject_cutout"} for t in graph.tasks)
    # Text still waits for every drawn layer, the cut-outs included.
    assert {"pet-normalize", "pet-tabby"} <= set(tasks["name-text-layout"].depends_on)


def test_separation_key_avoids_the_palette_hue():
    from app.artwork.task_graph import separation_key

    plan = make_plan()
    assert separation_key(plan)[0] == "#00FF00"
    plan.art_direction = plan.art_direction.model_copy(
        update={"palette": ["#22AA33", "#FFFFFF", "#101010"]}
    )
    assert separation_key(plan)[0] == "#FF00FF"
    # Greys and near-greys do not count as a hue.
    plan.art_direction = plan.art_direction.model_copy(update={"palette": ["#808080", "#8A8A8A"]})
    assert separation_key(plan)[0] == "#00FF00"


def test_subject_without_a_scene_layer_is_rejected():
    from app.artwork.contracts import ChoiceOptionV1, LayerSpecV1

    plan = make_plan()
    subject = LayerSpecV1(
        id="pet",
        order=2,
        type="choice",
        label="Pet",
        framing="canvas",
        role="subject_choice",
        options=[ChoiceOptionV1(key="golden", label="Golden", derivation="master")],
        default="golden",
    )
    plan.layers = [subject if layer.id == "background" else layer for layer in plan.layers]
    with pytest.raises(ValueError, match="subject_requires"):
        compile_task_graph(plan, PromptSetDraftV1(prompts=[]))
