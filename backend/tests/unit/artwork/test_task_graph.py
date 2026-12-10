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
    assert sum(task.provider == "muse" for task in graph.tasks) == 1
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
    assert sum(task.provider == "muse" for task in graph.tasks) == 2
    assert (
        next(task for task in graph.tasks if task.task_key == "frame-clean").operation
        == "remove_bg"
    )
    assert next(task for task in graph.tasks if task.task_key == "frame-align").depends_on == [
        "frame-clean"
    ]
