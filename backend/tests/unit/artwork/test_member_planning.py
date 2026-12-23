"""SYNTHETIC: member-type plans are made of a skeleton call plus one small call per type."""

import asyncio

from app.artwork.contracts import LayerPlanDraftV1, MemberGroupDraftV1
from app.artwork.member_planning import (
    group_payload,
    merge_member_layers,
    plan_members,
    route_issues,
    split_draft,
    unique_types,
)
from app.artwork.mock_fixtures import member_group_fixture, member_skeleton_fixture

FIELDS = {"man": ["man_hair", "man_top"], "woman": ["woman_hair"], "dog": ["dog_breed"]}


def skeleton():
    raw = member_skeleton_fixture("0" * 64, {})
    for member in raw["member_types"]:
        member["source_fields"] = FIELDS[member["key"]]
    return raw


DATA = {
    "idea": {"title": "x"},
    "market": {"niche": "y"},
    "source_personalization": [
        {"key": key, "type": "radio"} for keys in FIELDS.values() for key in keys
    ]
    + [{"key": "name", "type": "text"}],
    "max_options_per_layer": 6,
}


class Fake:
    def __init__(self):
        self.calls = []

    async def __call__(self, model, system, data, images=None):
        self.calls.append((model.__name__, system, data))
        if model is LayerPlanDraftV1:
            return LayerPlanDraftV1.model_validate(skeleton()), "m"
        kind = data["member_type"]["kind"]
        return MemberGroupDraftV1.model_validate(member_group_fixture(kind)), "m"


def run(coro):
    return asyncio.run(coro)


def test_one_skeleton_call_then_one_call_per_type_with_only_its_fields():
    fake = Fake()
    draft, model = run(plan_members(fake, ["member_groups"], DATA))
    names = [c[0] for c in fake.calls]
    assert names.count("LayerPlanDraftV1") == 1 and names.count("MemberGroupDraftV1") == 3
    assert model == "m"
    seen = {c[2]["member_type"]["key"]: c[2] for c in fake.calls if c[0] == "MemberGroupDraftV1"}
    for key, fields in FIELDS.items():
        assert [f["key"] for f in seen[key]["source_personalization"]] == fields
    # The skeleton never asked for member layers; the merge holds every type's layers.
    assert "NO base_character" in fake.calls[0][1]
    by_group = {layer.group for layer in draft.layers if layer.role.startswith("part_")}
    assert by_group == {"man", "woman", "dog"}
    assert len({layer.id for layer in draft.layers}) == len(draft.layers)


def test_group_payload_holds_only_that_types_fields():
    skel = LayerPlanDraftV1.model_validate(skeleton())
    member = next(m for m in unique_types(skel) if m.key == "dog")
    payload = group_payload(DATA, skel, member)
    assert [f["key"] for f in payload["source_personalization"]] == ["dog_breed"]
    assert "name" not in str(payload["source_personalization"])


def test_merge_forces_group_key_and_applies_option_caps():
    skel = LayerPlanDraftV1.model_validate(skeleton())
    member = next(m for m in unique_types(skel) if m.key == "man")
    raw = member_group_fixture("person")
    hair = next(layer for layer in raw["layers"] if layer["id"] == "hair")
    hair["group"] = "wrong"
    hair["options"] = [
        {"key": f"style-{i}", "label": f"S{i}", "derivation": "master" if i == 0 else "generate"}
        for i in range(10)
    ]
    hair["default"] = "style-0"
    layers = merge_member_layers(member, MemberGroupDraftV1.model_validate(raw).layers)
    assert {layer.group for layer in layers} == {"man"}
    merged_hair = next(layer for layer in layers if layer.role == "part_hair")
    assert merged_hair.id == "man-hair"
    assert len(merged_hair.options) == 6  # the owner's hair cap


def test_issue_routing_by_type_fields_and_group():
    skel = LayerPlanDraftV1.model_validate(skeleton())
    members = unique_types(skel)
    issues = [
        "field_unmapped: personalization fields woman_hair are rendered by no layer",
        "part_without_base: group dog has part_* layers but no base_character",
        "member_slots_missing: add member_slot layers",
    ]
    rest, by_type = route_issues(issues, members, {})
    assert rest == [issues[2]]
    assert set(by_type) == {"woman", "dog"}


def test_a_group_issue_recalls_only_that_group():
    first = Fake()
    draft, _ = run(plan_members(first, ["member_groups"], DATA))
    fake = Fake()
    revised, _ = run(
        plan_members(
            fake,
            ["member_groups"],
            DATA,
            previous=draft,
            issues=["field_unmapped: personalization fields woman_hair are rendered by no layer"],
        )
    )
    assert [c[0] for c in fake.calls] == ["MemberGroupDraftV1"]
    assert fake.calls[0][2]["member_type"]["key"] == "woman"
    assert "woman_hair" in fake.calls[0][1] and fake.calls[0][2]["previous_layers"]
    assert {layer.group for layer in revised.layers if layer.role.startswith("part_")} == {
        "man",
        "woman",
        "dog",
    }


def test_a_skeleton_issue_recalls_only_the_skeleton_without_member_layers():
    first = Fake()
    draft, _ = run(plan_members(first, ["member_groups"], DATA))
    fake = Fake()
    run(
        plan_members(
            fake,
            ["member_groups"],
            DATA,
            previous=draft,
            issues=["member_slots_missing: add member_slot layers"],
        )
    )
    assert [c[0] for c in fake.calls] == ["LayerPlanDraftV1"]
    kept = fake.calls[0][2]["previous_plan"]["layers"]
    assert not [layer for layer in kept if layer.get("group") in FIELDS]
    assert split_draft(draft)[1].keys() == FIELDS.keys()


def test_pair_colours_pairs_every_shape_with_every_listed_colour() -> None:
    from app.artwork.contracts import ChoiceOptionV1, DraftLayerV1
    from app.artwork.member_planning import pair_colours

    def opt(key: str, derivation: str, hex_: str | None = None) -> ChoiceOptionV1:
        return ChoiceOptionV1(key=key, label=key, derivation=derivation, color_hex=hex_)  # type: ignore[arg-type]

    layer = DraftLayerV1.model_validate(
        {
            "id": "hair",
            "type": "choice",
            "label": "Hair",
            "framing": "box",
            "role": "part_hair",
            "options": [
                opt("bob", "master").model_dump(),
                opt("curly", "generate").model_dump(),
                opt("black", "recolor", "#111111").model_dump(),
                opt("red", "recolor", "#aa2200").model_dump(),
            ],
            "default": "bob",
        }
    )
    keys = [o.key for o in pair_colours(layer).options]
    assert keys == ["bob", "curly", "bob-black", "bob-red", "curly-black", "curly-red"]


def test_a_type_call_that_times_out_is_asked_again_alone():
    from app.ai.base import AIProviderError

    class Flaky(Fake):
        failed = False

        async def __call__(self, model, system, data, images=None):
            if model is MemberGroupDraftV1 and data["member_type"]["key"] == "man":
                if not self.failed:
                    self.failed = True
                    self.calls.append(("timeout", system, data))
                    raise AIProviderError("timeout", retryable=True)
            return await super().__call__(model, system, data, images)

    fake = Flaky()
    draft, _ = run(plan_members(fake, ["member_groups"], DATA))
    names = [c[0] for c in fake.calls]
    assert names.count("LayerPlanDraftV1") == 1 and names.count("MemberGroupDraftV1") == 3
    assert names.count("timeout") == 1
    assert "man" in {layer.group for layer in draft.layers}


def test_slot_options_come_from_the_member_types_the_model_chose():
    raw = skeleton()
    for layer in raw["layers"]:
        if layer.get("role") == "member_slot":
            layer["options"] = []
            layer["default"] = "nobody"
    draft = LayerPlanDraftV1.model_validate(raw)
    slots = [layer for layer in draft.layers if layer.role == "member_slot"]
    assert slots
    for slot in slots:
        assert [o.key for o in slot.options] == [m.key for m in draft.member_types]
        assert slot.default == draft.member_types[0].key


def test_a_planned_member_type_covers_its_own_fields():
    from app.artwork.plan_review import unmapped_fields

    draft, _ = run(plan_members(Fake(), ["member_groups"], DATA))
    for layer in draft.layers:
        object.__setattr__(layer, "source_field", None)
    all_type_fields = [key for keys in FIELDS.values() for key in keys]
    assert unmapped_fields(draft, all_type_fields) == []
    assert unmapped_fields(draft, ["name_unplanned"]) == ["name_unplanned"]


def test_a_type_that_keeps_failing_is_left_out_and_the_plan_goes_on():
    from app.ai.base import AIProviderError

    class Broken(Fake):
        async def __call__(self, model, system, data, images=None):
            if model is MemberGroupDraftV1 and data["member_type"]["key"] == "woman":
                raise AIProviderError("output_truncated")
            return await super().__call__(model, system, data, images)

    draft, _ = run(plan_members(Broken(), ["member_groups"], DATA))
    assert [m.key for m in draft.member_types] == ["man", "dog"]
    assert "woman" not in {layer.group for layer in draft.layers}
    for slot in (layer for layer in draft.layers if layer.role == "member_slot"):
        assert [o.key for o in slot.options] == ["man", "dog"]
        assert slot.default in {"man", "dog"}


def test_final_choice_layer_fixes_a_default_that_is_not_an_option():
    from app.artwork.contracts import LayerSpecV1

    layer = LayerSpecV1.model_validate(
        {
            "id": "hair",
            "order": 1,
            "type": "choice",
            "label": "Hair",
            "framing": "canvas",
            "role": "part_hair",
            "default": "gone",
            "options": [
                {"key": "bob", "label": "Bob", "derivation": "master"},
                {"key": "bob", "label": "Bob", "derivation": "generate"},
                {"key": "curly", "label": "Curly", "derivation": "generate"},
            ],
        }
    )
    assert layer.default == "bob" and [o.key for o in layer.options] == ["bob", "curly"]
