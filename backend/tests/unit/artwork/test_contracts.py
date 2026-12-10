import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.artwork.contracts import (
    ArtworkPlanV1,
    Box,
    Canvas,
    DraftLayerV1,
    GenerationPromptV1,
    LayerPlanDraftV1,
    LayraManifestV0,
    NormBox,
    QAReportV1,
    TaskGraphV1,
    TaskPromptDraftV1,
    TaskSpecV1,
    TextStrokeV1,
)
from app.scripts.export_contract_schemas import SCHEMA_DIR, SCHEMAS, schema_text

FIXTURES = Path(__file__).resolve().parents[4] / "docs/contracts/fixtures"


@pytest.fixture
def plan_data():
    return json.loads((FIXTURES / "ornament-plan.example.json").read_text(encoding="utf-8"))


def test_fixture_and_schemas_current(plan_data):
    plan = ArtworkPlanV1.model_validate(plan_data)
    assert plan.package_grade == "draft"
    assert "SYNTHETIC" in plan.print.source
    for model in SCHEMAS:
        assert (SCHEMA_DIR / f"{model.__name__}.json").read_text(encoding="utf-8") == schema_text(
            model
        )


@pytest.mark.parametrize(
    "model,data",
    [
        (Box, dict(x=-1, y=0, w=1, h=1)),
        (Box, dict(x=0, y=0, w=0, h=1)),
        (Canvas, dict(width=9001, height=1)),
        (Canvas, dict(width=1, height=0)),
        (NormBox, dict(x=0.8, y=0, w=0.3, h=0.5)),
        (NormBox, dict(x=0, y=0, w=0, h=1)),
        (TextStrokeV1, dict(color="red", width=2)),
        (TextStrokeV1, dict(color="#000000", width=65)),
    ],
)
def test_geometry_and_stroke_bounds(model, data):
    with pytest.raises(ValidationError):
        model.model_validate(data)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p["layers"][0].update(id="../escape"),
        lambda p: p["layers"][0].update(id="x" * 49),
        lambda p: p["layers"][1].update(id="background"),
        lambda p: p["layers"][1].update(order=4),
        lambda p: p["layers"][0].update(options=[]),
        lambda p: p["layers"][0].update(default="missing"),
        lambda p: p["layers"][0]["options"][1].update(key="sage"),
        lambda p: p["layers"][0]["options"][0].update(derivation="recolor"),
        lambda p: p["layers"][0]["options"][1].update(derivation="master"),
        lambda p: p["layers"][1].update(box=None),
        lambda p: p["layers"][1].update(fit=None),
        lambda p: p["layers"][1].update(mask_shape=None),
        lambda p: p["layers"][3].update(max_length=65),
        lambda p: p["layers"][3].update(font_id=None),
        lambda p: p["layers"][3].update(color=None),
        lambda p: p["layers"][3].update(box=None),
        lambda p: p["layers"][3].update(options=p["layers"][0]["options"]),
        lambda p: p["layers"][2].update(options=p["layers"][0]["options"]),
        lambda p: p["layers"][1]["box"].update(x=999),
        lambda p: p["reserved_regions"][0]["box"].update(w=999),
        lambda p: p.update(reserved_regions=[]),
        lambda p: p["reserved_regions"][0].update(kind="text"),
        lambda p: p.update(package_grade="production"),
        lambda p: p.update(untrusted_path="/tmp/file"),
    ],
)
def test_plan_invalid_rules(plan_data, mutation):
    mutation(plan_data)
    with pytest.raises(ValidationError):
        ArtworkPlanV1.model_validate(plan_data)


def test_production_geometry(plan_data):
    plan_data.update(package_grade="production", blockers=[])
    plan_data["supplier"]["geometry_status"] = "verified"
    plan_data["print"] = dict(
        width_mm=84.6666667, height_mm=84.6666667, dpi=300, source="SYNTHETIC fixture"
    )
    ArtworkPlanV1.model_validate(plan_data)
    for field, value in [
        ("width_mm", 100),
        ("height_mm", 0),
        ("width_mm", float("nan")),
    ]:
        invalid = copy.deepcopy(plan_data)
        invalid["print"][field] = value
        with pytest.raises(ValidationError):
            ArtworkPlanV1.model_validate(invalid)


def test_production_px_only_geometry(plan_data):
    plan_data.update(package_grade="production", blockers=[])
    plan_data["supplier"]["geometry_status"] = "verified"
    plan_data["print"] = dict(width_mm=None, height_mm=None, dpi=None, source="printify_api_px")
    ArtworkPlanV1.model_validate(plan_data)
    plan_data["supplier"]["geometry_status"] = "partial"
    with pytest.raises(ValidationError):
        ArtworkPlanV1.model_validate(plan_data)


def task(key="master", **updates):
    return dict(task_key=key, operation="normalize", provider="cpu", output_role=key, **updates)


def graph(tasks):
    return dict(plan_hash="a" * 64, tasks=tasks)


def test_graph_order_cycle_and_references():
    valid = graph(
        [
            task(
                "second",
                depends_on=["first"],
                input_task_keys=["first"],
                reference_task_keys=["first"],
            ),
            task("first"),
        ]
    )
    assert TaskGraphV1.model_validate(valid).topological_order() == ["first", "second"]
    for tasks in [
        [task(), task()],
        [task(depends_on=["missing"])],
        [task(input_task_keys=["missing"])],
        [task(reference_task_keys=["missing"])],
        [task("first", depends_on=["second"]), task("second", depends_on=["first"])],
        [task("first", depends_on=["first"])],
    ]:
        with pytest.raises(ValidationError):
            TaskGraphV1.model_validate(graph(tasks))
    with pytest.raises(ValidationError, match="first -> second -> first"):
        TaskGraphV1.model_validate(
            graph([task("first", depends_on=["second"]), task("second", depends_on=["first"])])
        )
    same_output = [task("first"), task("second")]
    same_output[1]["output_role"] = "first"
    with pytest.raises(ValidationError, match="output"):
        TaskGraphV1.model_validate(graph(same_output))


@pytest.mark.parametrize(
    "operation",
    [
        "normalize",
        "recolor",
        "mask",
        "remove_bg",
        "align",
        "layout_only",
        "compose",
        "package",
        "resolve_mockup",
    ],
)
def test_cpu_operations(operation):
    data = task()
    data["operation"] = operation
    TaskSpecV1.model_validate(data)
    for changes in [dict(provider="gemini"), dict(budget_units=1), dict(provider="muse")]:
        with pytest.raises(ValidationError):
            TaskSpecV1.model_validate(data | changes)


def test_generate_inspect_and_text_binding(plan_data):
    prompt = dict(
        prompt="Original botanical frame with empty center",
        prompt_version="v1",
        art_direction_hash="a" * 64,
    )
    data = dict(
        task_key="generate-name",
        layer_id="name",
        operation="generate",
        provider="muse",
        prompt=prompt,
        budget_units=1,
        output_role="master",
    )
    TaskSpecV1.model_validate(data)
    for changes in [
        dict(provider="cpu"),
        dict(prompt=None),
        dict(budget_units=0),
        dict(max_attempts=4),
    ]:
        with pytest.raises(ValidationError):
            TaskSpecV1.model_validate(data | changes)
    with pytest.raises(ValidationError, match="text layers"):
        TaskGraphV1.model_validate(
            graph([data]), context={"plan": ArtworkPlanV1.model_validate(plan_data)}
        )
    with pytest.raises(ValidationError, match="unknown plan layer"):
        TaskGraphV1.model_validate(
            graph([data | dict(layer_id="absent")]),
            context={"plan": ArtworkPlanV1.model_validate(plan_data)},
        )
    TaskSpecV1.model_validate(
        dict(task_key="inspect", operation="inspect", provider="gemini", output_role="qa")
    )
    with pytest.raises(ValidationError):
        TaskSpecV1.model_validate(
            dict(task_key="inspect", operation="inspect", provider="cpu", output_role="qa")
        )
    with pytest.raises(ValidationError):
        GenerationPromptV1.model_validate(prompt | dict(prompt="x" * 3801))


def test_draft_restrictions(plan_data):
    draft = dict(
        id="background",
        type="image",
        label="Background",
        role="background",
        framing="canvas",
        prompt_intent="Original soft botanical artwork",
    )
    DraftLayerV1.model_validate(draft)
    # Small model slips are repaired, not rejected (owner decision 2026-12-10).
    assert DraftLayerV1.model_validate(draft | dict(prompt_intent=None)).prompt_intent
    assert (
        len(DraftLayerV1.model_validate(draft | dict(prompt_intent="x" * 601)).prompt_intent) == 600
    )
    fixed = DraftLayerV1.model_validate(draft | dict(framing="box", box=dict(x=30, y=0, w=1, h=1)))
    assert fixed.box is not None and fixed.box.x + fixed.box.w <= 1
    for changes in [
        dict(provider="muse"),
        dict(storage_key="a"),
    ]:
        with pytest.raises(ValidationError):
            DraftLayerV1.model_validate(draft | changes)
    LayerPlanDraftV1.model_validate(
        dict(
            concept_title="Original idea", art_direction=plan_data["art_direction"], layers=[draft]
        )
    )
    with pytest.raises(ValidationError):
        TaskPromptDraftV1(
            task_key="master", prompt="English artwork", negative_constraints=["x"] * 13
        )


@pytest.mark.parametrize(
    "checks,expected",
    [
        ([], "unknown"),
        ([("minor", "pass")], "pass"),
        ([("minor", "warn")], "warn"),
        ([("major", "fail")], "fail"),
        ([("critical", "unknown"), ("major", "fail")], "unknown"),
        ([("critical", "unknown"), ("critical", "fail")], "fail"),
    ],
)
def test_qa_aggregation(checks, expected):
    report = QAReportV1(
        plan_hash="a" * 64,
        overall="pass",
        checks=[
            dict(
                check_id=str(i),
                check_version="v1",
                severity=severity,
                status=status,
                message="SYNTHETIC",
            )
            for i, (severity, status) in enumerate(checks)
        ],
        visual_qa={"advisory": "pass"},
    )
    assert report.overall == expected


def test_layra_brief_manifest():
    data = json.loads((FIXTURES / "layra-brief.example.json").read_text(encoding="utf-8"))
    manifest = LayraManifestV0.model_validate(data)
    assert manifest.model_dump() == data
    assert json.loads(manifest.model_dump_json()) == data
    assert "folder" not in manifest.model_dump()["layers"][2]
    assert "maxLength" in manifest.model_dump()["layers"][2]
