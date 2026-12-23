"""SYNTHETIC member types: groups of layers placed in slots (a family-style product)."""

import io

import pytest
from PIL import Image
from test_planner import make_plan

from app.artwork.character_graph import arrange_layers, generation_keys
from app.artwork.composer import ComposeLayer, compose, preview_inputs
from app.artwork.contracts import LayerSpecV1, PromptSetDraftV1
from app.artwork.mock_fixtures import family_layers
from app.artwork.plan_review import group_issues
from app.artwork.task_graph import compile_task_graph
from app.artwork.task_graph import generation_keys as plan_keys


def family_plan():
    plan = make_plan()
    layers = [LayerSpecV1.model_validate(raw) for raw in family_layers(1000, 1000)]
    plan.layers = arrange_layers(layers)
    return plan


def compiled(plan):
    prompts = PromptSetDraftV1(
        prompts=[dict(task_key=k, prompt=f"Original SYNTHETIC member {k}") for k in plan_keys(plan)]
    )
    return {t.task_key: t for t in compile_task_graph(plan, prompts).tasks}


def test_each_group_gets_its_own_prefixed_tasks_and_every_option_is_separated():
    plan = family_plan()
    tasks = compiled(plan)
    keys = set(tasks)
    assert {"scene-master", "background-clean", "dog-type-master"} <= keys
    assert "man-type-master" not in keys
    assert "woman-type-master" not in keys
    assert {"man-type-mannequin", "woman-type-mannequin"} <= keys
    assert "dog-type-mannequin" not in keys
    for group in ("man", "woman"):
        assert f"{group}-base-character-draft" not in keys
        assert f"{group}-base-character-master" not in keys
        assert f"{group}-{group}-hair-short-master" not in keys
        assert tasks[f"{group}-type-mannequin"].reference_task_keys == ["scene-master"]
        assert tasks[f"{group}-base-character-separate"].reference_task_keys == [
            f"{group}-type-mannequin"
        ]
        assert {
            f"{group}-base-character-separate",
            f"{group}-base-character-normalize",
            f"{group}-{group}-hair-short-separate",
            f"{group}-{group}-hair-short-layer",
            f"{group}-{group}-hair-long-master",
            f"{group}-{group}-hair-long-separate",
            f"{group}-{group}-hair-long-layer",
            f"{group}-{group}-top-tee-separate",
            f"{group}-{group}-top-shirt-master",
            f"{group}-{group}-top-shirt-separate",
        } <= keys
        part = tasks[f"{group}-{group}-hair-long-layer"]
        assert part.operation == "separate_layer"
        assert part.params["register_to"] == "scene-master"
        assert part.params["crop_to_task"] == f"{group}-base-character-normalize"
        assert part.input_task_keys[-1] == f"{group}-base-character-normalize"
        review = tasks[f"{group}-{group}-hair-long"]
        assert review.params["part_review_base"] == f"{group}-base-character-normalize"
        assert review.params["fit"] == "contain"
        assert tasks[f"{group}-{group}-top-shirt-master"].reference_task_keys == ["scene-master"]
    # Pets: default breed reuses dog-type-master; non-default breed edits it.
    assert "dog-dog-breed-lab-master" not in keys
    assert tasks["dog-dog-breed-lab-separate"].reference_task_keys == ["dog-type-master"]
    assert tasks["dog-dog-breed-lab"].params["crop_to_content"] is True
    assert tasks["dog-dog-breed-lab"].params["shadow"] is True
    assert tasks["dog-dog-breed-pug-master"].reference_task_keys == ["dog-type-master"]
    lift = tasks["dog-dog-breed-pug"]
    assert lift.operation == "separate_layer"
    assert lift.params["register_to"] == "dog-type-master"
    assert lift.params["crop_to_task"] == "dog-dog-breed-lab"
    assert lift.params["shadow"] is True
    assert not {t.operation for t in tasks.values()} & {"region_mask", "extract_overlay"}
    assert not [k for k in keys if "probe" in k]
    # Slots place groups; they draw nothing.
    assert not [k for k in keys if k.startswith("slot-")]


def test_groups_share_style_and_frame():
    tasks = compiled(family_plan())
    assert tasks["scene-master"].reference_task_keys == []
    assert tasks["background-clean"].reference_task_keys == ["scene-master"]
    assert tasks["dog-type-master"].reference_task_keys == ["scene-master"]
    assert tasks["man-type-mannequin"].reference_task_keys == ["scene-master"]
    assert tasks["man-base-character-separate"].reference_task_keys == ["man-type-mannequin"]
    assert tasks["dog-dog-breed-lab-separate"].reference_task_keys == ["dog-type-master"]


def test_generation_keys_list_drafted_tasks_per_group():
    plan = family_plan()
    keys = generation_keys(plan)
    assert "scene-master" in keys
    assert "man-base-character-master" not in keys
    assert "man-man-hair-short-master" not in keys
    assert "man-man-hair-long-master" in keys and "dog-dog-breed-pug-master" in keys
    assert not [k for k in keys if k.endswith("-separate") or k.endswith("-draft")]
    assert len(keys) == len(set(keys))
    assert set(keys) == set(plan_keys(plan))


def test_arrange_orders_inside_groups_and_shares_one_frame():
    plan = family_plan()
    by_id = {layer.id: layer for layer in plan.layers}
    assert [layer.order for layer in plan.layers] == list(range(1, len(plan.layers) + 1))
    assert by_id["man-body"].order < by_id["man-top"].order < by_id["man-hair"].order
    assert by_id["woman-body"].order > by_id["man-hair"].order
    frame = by_id["man-body"].box
    for layer in plan.layers:
        if layer.group and layer.role != "name":
            assert layer.box == frame or layer.type == "text"
    assert by_id["slot-1"].order > by_id["dog-breed"].order


def test_plain_character_plan_is_untouched_by_groups():
    plan = make_plan()
    layers = [
        LayerSpecV1(
            id="character",
            order=1,
            type="image",
            label="C",
            framing="canvas",
            role="base_character",
        )
    ]
    assert [layer.group for layer in arrange_layers(layers)] == [None]
    assert generation_keys(plan.model_copy(update={"layers": layers})) == ["base-character-master"]


def draft(layers):
    from app.artwork.contracts import LayerPlanDraftV1

    return LayerPlanDraftV1.model_validate(
        {
            "concept_title": "x",
            "art_direction": {
                "style": "s",
                "palette": ["#112233"],
                "lighting": "l",
                "motifs": [],
            },
            "layers": [
                {
                    **raw,
                    "box": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
                    "prompt_intent": "x",
                    "options": [{k: v for k, v in o.items()} for o in raw.get("options", [])],
                }
                for raw in layers
            ],
        }
    )


def raw_layers():
    return [
        {k: v for k, v in raw.items() if k not in {"order"}}
        | ({"max_length": raw.get("max_length")} if raw["type"] == "text" else {})
        for raw in family_layers(1000, 1000)
    ]


def test_group_review_accepts_a_complete_family_plan():
    assert group_issues(draft(raw_layers()), ["member_groups"]) == []


@pytest.mark.parametrize(
    ("edit", "code"),
    [
        (lambda ls: [x for x in ls if x["id"] != "man-body"], "part_without_base"),
        (
            lambda ls: [*ls, {**next(x for x in ls if x["id"] == "man-body"), "id": "man-body-2"}],
            "group_base_count",
        ),
        (
            lambda ls: [{**x, "group": None} if x["id"] == "man-hair" else x for x in ls],
            "part_group_missing",
        ),
        (
            lambda ls: [
                {
                    **x,
                    "options": [
                        *x["options"],
                        {"key": "ghost", "label": "Ghost", "derivation": "generate"},
                    ],
                }
                if x["id"] == "slot-1"
                else x
                for x in ls
            ],
            "slot_option_unknown",
        ),
        (lambda ls: [x for x in ls if x["role"] != "member_slot"], "member_slots_missing"),
        (
            lambda ls: [{**x, "group": "nowhere"} if x["id"] == "name-1" else x for x in ls],
            "name_group_unknown",
        ),
    ],
)
def test_group_review_rules(edit, code):
    issues = group_issues(draft(edit(raw_layers())), ["member_groups"])
    assert any(issue.startswith(code) for issue in issues), issues


def png(color, size, box=None):
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    if box:
        image.paste(Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), color), box[:2])
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def stack(plan):
    items = []
    for layer in plan.layers:
        size = (layer.box.w, layer.box.h) if layer.box else (1000, 1000)
        if layer.type == "choice" and layer.role != "member_slot":
            colors = {
                o.key: (255, 0, 0, 255) if o.key in {"short", "lab"} else (0, 0, 255, 255)
                for o in layer.options
            }
            items.append(
                ComposeLayer(
                    layer,
                    options={k: png(c, size, (0, 0, size[0], size[1])) for k, c in colors.items()},
                )
            )
        elif layer.type == "image":
            items.append(
                ComposeLayer(
                    layer, asset=png((0, 255, 0, 255), size, (0, size[1] // 2, size[0], size[1]))
                )
            )
        else:
            items.append(ComposeLayer(layer))
    return items


def pixel(data, xy):
    return Image.open(io.BytesIO(data)).convert("RGBA").getpixel(xy)


def test_composer_places_a_groups_stack_in_the_slot_bottom_aligned():
    plan = family_plan()
    layers = stack(plan)
    frame = next(item.spec.box for item in layers if item.spec.id == "man-body")
    assert (frame.w, frame.h) == (250, 500)
    # Defaults: slot-1 = man, slot-2 = woman. Region is (50, 300, 900, 500);
    # 12% name band (60px) puts the floor line at y = 740.
    data = compose(
        layers, plan.canvas, choices=preview_inputs(layers)["choices"], texts={}, photo="none"
    )
    assert pixel(data, (400, 710))[3] == 255  # inside the man stack, bottom-aligned on floor
    assert pixel(data, (60, 790))[3] == 0  # slot margin beside the stack
    assert pixel(data, (250, 750))[3] == 0  # in the name band below the floor line (no text)
    # Hair/top options cover the frame, so the last stack layer colour shows.
    assert pixel(data, (250, 500))[:3] == (255, 0, 0)  # first (default) option
    picked = compose(
        layers,
        plan.canvas,
        choices={"slot-1": "man", "slot-1/man-hair": "long", "slot-1/man-top": "shirt"},
        texts={},
        photo="none",
    )
    assert pixel(picked, (250, 500))[:3] == (0, 0, 255)
    # A different slot keeps its own member's choices.
    assert pixel(picked, (750, 500))[:3] == (255, 0, 0)


def test_pet_group_is_scaled_into_a_wide_slot_keeping_aspect_and_bottom():
    plan = family_plan()
    layers = stack(plan)
    data = compose(layers, plan.canvas, choices={"slot-2": "dog"}, texts={}, photo="none")
    # Floor line is at y = 740; dog is placed on the right side of the centred row.
    assert pixel(data, (600, 710))[3] == 255
    assert pixel(data, (570, 790))[3] == 0


def test_empty_slot_draws_nothing_and_its_name_is_skipped():
    plan = family_plan()
    layers = stack(plan)
    texts = {"name-1": "Ann", "name-2": "Bob"}
    both = compose(layers, plan.canvas, choices={}, texts=texts, photo="none")
    empty = compose(layers, plan.canvas, choices={"slot-1": ""}, texts=texts, photo="none")
    assert pixel(empty, (150, 710))[3] == 0
    assert pixel(both, (400, 710))[3] == 255
    # With only slot-2 enabled, slot-2 is centred in the region (x=500).
    assert pixel(empty, (500, 710))[3] == 255
    left = (50, 720, 350, 800)
    crop = lambda data: Image.open(io.BytesIO(data)).crop(left).getbbox()  # noqa: E731
    assert crop(both) is not None and crop(empty) is None
    assert Image.open(io.BytesIO(empty)).crop((400, 720, 600, 800)).getbbox() is not None


def test_compose_rejects_unknown_member_choices():
    plan = family_plan()
    layers = stack(plan)
    for bad in ({"slot-1/man-hair": "nope"}, {"slot-1": "cat"}, {"nowhere/man-hair": "short"}):
        with pytest.raises(ValueError, match="unknown choice"):
            compose(layers, plan.canvas, choices=bad, texts={}, photo="none")


def test_default_inputs_name_every_slot_option():
    layers = stack(family_plan())
    choices = preview_inputs(layers)["choices"]
    assert choices["slot-1"] == "man" and choices["slot-1/man-top"] == "tee"
    assert choices["slot-2/woman-hair"] == "short"


def test_scene_master_3_slot_6_type_task_graph():
    from app.artwork.contracts import Box

    plan = make_plan()
    frame = {"x": 0, "y": 0, "w": 200, "h": 400}

    def person(g: str) -> list[dict]:
        return [
            {
                "id": f"{g}-body",
                "order": 1,
                "type": "image",
                "label": f"{g.title()} Body",
                "framing": "box",
                "box": frame,
                "role": "base_character",
                "group": g,
            },
            {
                "id": f"{g}-skin",
                "order": 2,
                "type": "choice",
                "label": "Skin",
                "framing": "box",
                "box": frame,
                "role": "part_skin",
                "group": g,
                "default": "light",
                "options": [
                    {
                        "key": "light",
                        "label": "Light",
                        "derivation": "master",
                        "color_hex": "#f5d0b5",
                    },
                    {"key": "tan", "label": "Tan", "derivation": "recolor", "color_hex": "#c68b59"},
                ],
            },
            {
                "id": f"{g}-hair",
                "order": 3,
                "type": "choice",
                "label": "Hair",
                "framing": "box",
                "box": frame,
                "role": "part_hair",
                "group": g,
                "default": "short",
                "options": [
                    {"key": "short", "label": "Short", "derivation": "master"},
                    {"key": "long", "label": "Long", "derivation": "generate"},
                ],
            },
        ]

    def pet(g: str) -> dict:
        return {
            "id": f"{g}-breed",
            "order": 1,
            "type": "choice",
            "label": "Breed",
            "framing": "box",
            "box": frame,
            "role": "part_body",
            "group": g,
            "default": "a",
            "options": [
                {"key": "a", "label": "A", "derivation": "master"},
                {"key": "b", "label": "B", "derivation": "generate"},
            ],
        }

    all_types = ("man", "woman", "boy", "girl", "dog", "cat")
    raw = [
        {
            "id": "background",
            "order": 1,
            "type": "choice",
            "label": "Background",
            "framing": "canvas",
            "role": "background",
            "default": "sage",
            "options": [
                {"key": "sage", "label": "Sage", "derivation": "master", "color_hex": "#708866"},
                {"key": "rose", "label": "Rose", "derivation": "recolor", "color_hex": "#bc7780"},
            ],
        },
        *person("man"),
        *person("woman"),
        *person("boy"),
        *person("girl"),
        pet("dog"),
        pet("cat"),
    ]
    for idx, default in enumerate(("man", "woman", "boy"), 1):
        raw.append(
            {
                "id": f"slot-{idx}",
                "order": 1,
                "type": "choice",
                "label": f"Slot {idx}",
                "framing": "box",
                "box": {"x": 50 + (idx - 1) * 300, "y": 300, "w": 250, "h": 450},
                "role": "member_slot",
                "default": default,
                "options": [
                    {"key": g, "label": g.title(), "derivation": "master" if i == 0 else "generate"}
                    for i, g in enumerate(all_types)
                ],
            }
        )
    plan.layers = arrange_layers([LayerSpecV1.model_validate(r) for r in raw])
    plan.canvas.width = 1000
    plan.canvas.height = 1000
    plan.reserved_regions = []
    tasks = compiled(plan)
    keys = set(tasks)
    assert {"scene-master", "background-clean", "bg-normalize", "bg-rose"} <= keys
    assert "bg-master" not in keys
    assert tasks["bg-normalize"].input_task_keys == ["background-clean"]
    # Type masters only for non-default types (girl, dog, cat).
    for t in ("girl", "dog", "cat"):
        assert f"{t}-type-master" in keys
        assert tasks[f"{t}-type-master"].reference_task_keys == ["scene-master"]
    for t in ("man", "woman", "boy"):
        assert f"{t}-type-master" not in keys
        assert tasks[f"{t}-type-mannequin"].reference_task_keys == ["scene-master"]
        assert tasks[f"{t}-base-character-separate"].reference_task_keys == [f"{t}-type-mannequin"]
    assert tasks["girl-type-mannequin"].reference_task_keys == ["girl-type-master"]
    assert tasks["girl-base-character-separate"].reference_task_keys == ["girl-type-mannequin"]
    assert tasks["girl-girl-skin-region-separate"].reference_task_keys == ["girl-type-mannequin"]
    assert "dog-type-mannequin" not in keys
    assert "cat-type-mannequin" not in keys
    # Default & non-default part separations register_to the type's master image.
    assert tasks["man-man-hair-short-layer"].params["register_to"] == "scene-master"
    assert tasks["girl-girl-hair-long-layer"].params["register_to"] == "girl-type-master"
    assert tasks["man-man-hair-short"].params["fit"] == "contain"
    assert tasks["girl-girl-hair-long"].params["fit"] == "contain"
    assert tasks["dog-dog-breed-b"].params["register_to"] == "dog-type-master"
    assert isinstance(Box.model_validate(tasks["scene-master"].output_box), Box)


def test_composer_members_stay_where_the_scene_drew_them():
    from app.artwork.contracts import Box

    plan = family_plan()
    full = Box(x=0, y=0, w=plan.canvas.width, h=plan.canvas.height)
    drawn = {
        "man": (120, 340, 300, 720),
        "woman": (640, 360, 810, 720),
        "dog": (420, 540, 540, 720),
    }
    size = (plan.canvas.width, plan.canvas.height)
    items = []
    for layer in plan.layers:
        rect = drawn.get(layer.group) if layer.group else None
        if rect is not None and layer.type == "choice" and layer.role != "member_slot":
            items.append(
                ComposeLayer(
                    layer,
                    options={o.key: png((255, 0, 0, 255), size, rect) for o in layer.options},
                    scene_box=full,
                )
            )
        elif rect is not None and layer.type == "image":
            items.append(
                ComposeLayer(layer, asset=png((0, 255, 0, 255), size, rect), scene_box=full)
            )
        else:
            items.append(ComposeLayer(layer))
    # Full-canvas member layers are stacked in place: nothing is moved or scaled.
    out = compose(
        items, plan.canvas, choices=preview_inputs(items)["choices"], texts={}, photo="none"
    )
    im = Image.open(io.BytesIO(out)).convert("RGBA")
    left_bbox = im.crop((0, 0, 500, 1000)).getbbox()
    right_bbox = im.crop((500, 0, 1000, 1000)).getbbox()
    assert left_bbox is not None and left_bbox[:2] == (120, 340)
    assert right_bbox is not None and (right_bbox[0] + 500, right_bbox[1]) == (640, 360)
    # A slot left empty drops its member; the others stay exactly where they were.
    fewer = compose(items, plan.canvas, choices={"slot-1": ""}, texts={}, photo="none")
    fewer_bbox = Image.open(io.BytesIO(fewer)).convert("RGBA").getbbox()
    assert fewer_bbox == (640, 360, 810, 720)


def test_source_text_style_wins_over_plan_font():
    from app.artwork.source_text_styles import text_styles_from_campaign
    from app.artwork.text_placement import apply_placement

    campaign = {
        "artworks": [
            {
                "layers": [
                    {
                        "type": "curve-text",
                        "form_label": "Enter Name",
                        "typography": {"family": "Dancing Script", "size": 50},
                        "color": "#112233",
                        "stroke_enabled": True,
                        "stroke_color": "#ffffff",
                        "stroke_width": 6,
                        "rotate": -10,
                        "width": 200,
                        "curve_radius": 400,
                        "letter_spacing": 50,
                        "align": "center",
                    }
                ]
            }
        ]
    }
    styles = text_styles_from_campaign(campaign)
    assert len(styles) == 1
    layer = LayerSpecV1(
        id="name",
        order=1,
        type="text",
        label="Enter Name",
        framing="box",
        box={"x": 200, "y": 700, "w": 400, "h": 80},
        max_length=16,
        font_id="geist-regular",
        color="#000000",
        role="name",
    )
    updated = apply_placement(
        layer,
        {
            "layer_id": "name",
            "x": 200,
            "y": 700,
            "w": 400,
            "h": 80,
            "font_id": "geist-regular",
            "source_style": styles[0],
        },
        1000,
        1000,
    )
    assert updated.font_id == "dancing-script-regular"
    assert updated.color == "#112233"
    assert updated.strokes and updated.strokes[0].color == "#ffffff"
    assert updated.rotation == 10.0
    assert updated.curve is not None and updated.curve > 0
    assert updated.letter_spacing == 0.05


def test_executor_group_layers_stay_full_canvas(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4

    from app.artwork import executor, processors
    from app.artwork.contracts import TaskSpecV1

    calls: list[str] = []
    orig_norm = processors.normalize

    def spy_normalize(data, target, fit="cover"):
        calls.append(fit)
        return orig_norm(data, target, fit=fit)

    monkeypatch.setattr(processors, "normalize", spy_normalize)
    monkeypatch.setattr(
        processors,
        "separate_layer",
        lambda sep, opt, key_hex=None, base_png=None, shadow=True, accept_mismatch=False: (
            png((255, 0, 0, 255), (200, 200), (20, 20, 120, 180)),
            {"cc": 0.99},
        ),
    )

    plan = family_plan()
    layer = next(item for item in plan.layers if item.id == "man-hair")
    store_data: dict[str, bytes] = {
        "sep": png((0, 255, 0, 255), (200, 200)),
        "opt": png((255, 0, 0, 255), (200, 200)),
    }
    store = SimpleNamespace(
        get=lambda k: store_data[k],
        put=lambda data, **kw: store_data.__setitem__("out", data) or "out",
    )
    saved: list[dict] = []
    monkeypatch.setattr(executor, "save_asset", lambda *args, **kw: saved.append(kw))
    monkeypatch.setattr(executor, "_snapshot", lambda *args, **kw: None)

    def mk_task(key: str, op: str, inputs: list[str], params: dict):
        spec = TaskSpecV1.model_validate(
            {
                "task_key": key,
                "operation": op,
                "provider": "cpu",
                "layer_id": layer.id,
                "option_key": "short",
                "depends_on": inputs,
                "input_task_keys": inputs,
                "output_role": "asset",
                "output_box": {"x": 0, "y": 0, "w": 100, "h": 160},
                "params": params,
            }
        )
        return SimpleNamespace(
            id=uuid4(),
            plan_id=uuid4(),
            task_key=key,
            layer_id=layer.id,
            option_key="short",
            attempt=1,
            max_attempts=2,
            spec=spec.model_dump(mode="json"),
        ), spec

    parent_asset = SimpleNamespace(storage_key="opt", provenance={}, rights={})
    sep_asset = SimpleNamespace(storage_key="sep", provenance={}, rights={})
    monkeypatch.setattr(
        executor,
        "_parents",
        lambda s, t, keys, tasks: [sep_asset, parent_asset] if len(keys) == 2 else [parent_asset],
    )

    t1, s1 = mk_task(
        "man-hair-short-layer", "separate_layer", ["s", "o"], {"crop_to_content": True}
    )
    executor._cpu(None, store, t1, s1, plan, {})  # type: ignore[arg-type]
    t2, s2 = mk_task("man-hair-short", "normalize", ["o"], {})
    executor._cpu(None, store, t2, s2, plan, {})  # type: ignore[arg-type]
    assert calls == ["cover", "cover"]
    assert "scene_box" in saved[0]["provenance"]
