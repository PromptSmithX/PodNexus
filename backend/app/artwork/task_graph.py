"""Compile immutable, validated tasks; persist without resetting existing work."""

from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.artwork import character_graph
from app.artwork.contracts import (
    ArtworkPlanV1,
    Box,
    ChoiceOptionV1,
    GenerationPromptV1,
    LayerSpecV1,
    LayerType,
    PromptSetDraftV1,
    TaskGraphV1,
    TaskOperation,
    TaskProvider,
    TaskSpecV1,
)
from app.artwork.prompt_compiler import canonical_hash, compile
from app.artwork.separation import (
    SEPARATE_ATTEMPTS,
    SEPARATE_PROMPT,
    SEPARATE_RETRY,
    separation_key,
)
from app.models import ArtworkPlan, ArtworkTask

PROVIDER_CONFIG_REVISION = "layer-first.v3"
# The host accepts at most 4 reference images; one slot stays free for the photo guide.
MAX_SOURCE_REFERENCES = 3
MAX_MOCKUPS = 6
# A normalize that finds a variant sheet redraws its master up to twice.
SHEET_ATTEMPTS = 3
MOCKUP_CLEAN_PROMPT = (
    "Use the reference image as the exact base: same product, same shape and thickness, "
    "same camera angle, lighting, reflections, background, hanger, string or hardware. "
    "Show the product as a completely BLANK, unprinted item: its whole {technique} face is "
    "one plain continuous colour of the bare material (for a white item pure clean white) "
    "with only the natural shading and gloss of the material, edge to edge. Remove every "
    "printed motif, flower, leaf, letter and mark, including near the rim. Every pixel "
    "outside the product stays identical. No new text, marks or objects."
)


MOCKUP_REMOVE_OBJECT_PROMPT = (
    "Use the reference image as the exact base: same background, lighting and camera. "
    "Remove the decorated object in the middle completely (its whole cut-out shape, every "
    "edge and its shadow) and fill the area with the background exactly as it continues "
    "around it; keep any hanging string, ribbon or hook above it. Every other pixel stays "
    "identical. No new objects, text or marks."
)


# The main art is drawn with sample lettering (a designer's mock-up); this edit removes it so
# live text can be set exactly where it was, measured from the two images.
TEXT_ERASE_PROMPT = (
    "Use the reference image as the exact base: same subject, arrangement, framing, size, "
    "position, rendering style, colours and background. Remove every letter, number and "
    "word completely, with their outlines and shadows, and restore the surface beneath them "
    "so it continues naturally with the same colour, texture, lighting and detail as around "
    "it. Every other pixel stays identical. No new text, letters, numbers or marks."
)


# A swappable subject is drawn in its scene; this edit removes it so code can measure it.
SUBJECT_ERASE_PROMPT = (
    "Use the reference image as the exact base: same scene, framing, rendering style, "
    "colours and lighting. Remove the {subject} completely, with its cast shadow and "
    "reflections, and redraw what is behind and beneath it (surface, wall, floor, ground) "
    "continuing naturally in the same style. Every other pixel stays identical. No new "
    "objects, text or marks."
)
# The other options are edits of the scene: only the subject changes.
SUBJECT_SWAP_PROMPT = (
    "Use the reference image as the exact base. Replace the {subject} with {option}; keep "
    "the same pose, size, position, lighting and rendering style, and give it its own "
    "natural cast shadow. Change nothing else: every other pixel stays identical. No new "
    "text or marks."
)


def scene_layer(plan: ArtworkPlanV1) -> str | None:
    """The top whole-canvas design layer (a background only when it is the only whole-canvas
    art): it carries the sample lettering and the swappable subject."""
    if character_graph.has_character(plan):
        return None
    whole = [
        layer
        for layer in plan.layers
        if layer.type in (LayerType.IMAGE, LayerType.CHOICE)
        and layer.role not in ("frame_overlay", "subject_choice")
        and (
            layer.box is None
            or (
                layer.box.x == 0
                and layer.box.y == 0
                and layer.box.w == plan.canvas.width
                and layer.box.h == plan.canvas.height
            )
        )
    ]
    # A design layer over a background carries the text; a lone background is the design.
    designs = [layer for layer in whole if "background" not in layer.role] or whole
    return max(designs, key=lambda layer: layer.order).id if designs else None


def text_carrier(plan: ArtworkPlanV1) -> str | None:
    """The art layer drawn with the sample lettering: the top whole-canvas design layer
    (a background only when it is the only whole-canvas art).

    None when the plan has no text, is a character build (parts are edited, not lettered)
    or has no whole-canvas image/choice layer.
    """
    if not any(layer.type == LayerType.TEXT for layer in plan.layers):
        return None
    return scene_layer(plan)


def prefix(layer_id: str) -> str:
    return {"background": "bg", "frame-overlay": "frame"}.get(layer_id, layer_id)


def _scene_bg_layer(plan: ArtworkPlanV1) -> LayerSpecV1 | None:
    return next(
        (
            layer
            for layer in plan.layers
            if layer.role == "background"
            and layer.type in (LayerType.IMAGE, LayerType.CHOICE)
            and not character_graph.is_group_layer(layer)
        ),
        None,
    )


def generation_keys(plan: ArtworkPlanV1) -> list[str]:
    character = character_graph.has_character(plan)
    member_slots = character_graph.has_member_slots(plan)
    bg_layer = _scene_bg_layer(plan) if member_slots else None
    keys: list[str] = character_graph.generation_keys(plan) if character else []
    for layer in plan.layers:
        if character and (layer.role == "base_character" or layer.role.startswith("part_")):
            continue
        base = prefix(layer.id)
        if layer.role in ("subject_choice", character_graph.SLOT_ROLE):
            continue
        if layer.type in (LayerType.IMAGE, LayerType.CHOICE):
            if layer is not bg_layer:
                keys.append(base + "-master")
            keys.extend(
                base + "-" + option.key + "-master"
                for option in layer.options
                if option.derivation == "generate"
            )
    return keys


def _source_tasks(source_image_ids: Sequence[UUID | str]) -> list[TaskSpecV1]:
    """Crawled source photos become reference assets (never layers) for the first draw."""
    return [
        TaskSpecV1(
            task_key=f"source-ref-{number}",
            operation=TaskOperation.SOURCE_REFERENCE,
            provider=TaskProvider.STORAGE,
            option_key=f"source-{number}",
            params={"product_image_id": str(image_id)},
            output_role="source_reference",
        )
        for number, image_id in enumerate(source_image_ids[:MAX_SOURCE_REFERENCES], start=1)
    ]


def _sheet_guard(common: dict[str, Any], master: str, also: list[str]) -> dict[str, Any]:
    """A drawn image that turns out to be a sheet of variants is drawn again (bounded)."""
    return {
        **common,
        "max_attempts": SHEET_ATTEMPTS,
        "params": {
            **common["params"],
            "detect_sheet": True,
            "regenerate_task_key": master,
            "regenerate_also": also,
        },
    }


def _overlaps(a: Box, b: Box) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


def compile_task_graph(
    plan: ArtworkPlanV1,
    prompts: PromptSetDraftV1,
    source_image_ids: Sequence[UUID | str] = (),
) -> TaskGraphV1:
    expected = generation_keys(plan)
    drafts = {draft.task_key: draft for draft in prompts.prompts}
    if len(drafts) != len(prompts.prompts) or set(drafts) != set(expected):
        raise ValueError("generation_prompt_keys_mismatch")
    tasks = _source_tasks(source_image_ids)
    source_keys = [task.task_key for task in tasks]
    assets: list[str] = []
    character = character_graph.has_character(plan)
    member_slots = character_graph.has_member_slots(plan)
    bg_layer = _scene_bg_layer(plan) if member_slots else None
    canvas_box = Box(x=0, y=0, w=plan.canvas.width, h=plan.canvas.height)
    photos = [layer for layer in plan.layers if layer.type == LayerType.PHOTO]
    # The bottom-most art layer being a choice (no fixed image under it): its options are
    # whole alternative designs, drawn on their own rather than as edits of one master.
    art = sorted(
        (layer for layer in plan.layers if layer.type in (LayerType.IMAGE, LayerType.CHOICE)),
        key=lambda layer: layer.order,
    )
    main_choice = art[0].id if art and art[0].type == LayerType.CHOICE and not character else None
    zones: list[dict[str, Any]] = [
        {
            "kind": region.kind,
            "x": round(region.box.x / plan.canvas.width, 5),
            "y": round(region.box.y / plan.canvas.height, 5),
            "w": round(region.box.w / plan.canvas.width, 5),
            "h": round(region.box.h / plan.canvas.height, 5),
        }
        for region in plan.reserved_regions
        if region.kind != "safe"
    ]
    # One-colour production: the prompt compiler asks for a single solid colour mark.
    mono_params: dict[str, Any] = (
        {"print_method": "mono_engraving"} if plan.print_method == "mono_engraving" else {}
    )
    if member_slots:
        character_tasks, assets = character_graph.build_scene_members(
            plan, drafts, source_keys, bg_layer=bg_layer, zones=zones, mono_params=mono_params
        )
        tasks.extend(character_tasks)
    elif character:
        character_tasks, assets = character_graph.build(plan, drafts, source_keys)
        tasks.extend(character_tasks)

    def add(key: str, operation: str, provider: str = "cpu", **kwargs: object) -> TaskSpecV1:
        task = TaskSpecV1.model_validate(
            {"task_key": key, "operation": operation, "provider": provider, **kwargs}
        )
        tasks.append(task)
        return task

    text_layers: list[tuple[str, dict[str, Any]]] = []
    carrier = text_carrier(plan)
    subjects = [layer for layer in plan.layers if layer.role == "subject_choice"]
    scene = scene_layer(plan) if subjects else None
    if subjects and (scene is None or len(subjects) > 1):
        # The subject is drawn in, and measured against, one whole-canvas scene layer.
        raise ValueError("subject_requires_one_subject_and_a_scene")
    subject_info: dict[str, Any] | None = None
    if subjects:
        subject_layer = subjects[0]
        if sum(o.derivation == "master" for o in subject_layer.options) != 1:
            raise ValueError("choice_requires_one_master")
        first = next(o for o in subject_layer.options if o.derivation == "master")
        subject_info = {
            "label": first.label,
            "intent": first.prompt_intent or first.label,
            "separate": prefix(subject_layer.id) + "-" + first.key + "-separate",
            "layer": prefix(subject_layer.id),
        }
    scene_chain: list[str] = []
    from app.artwork.composer import sample_text

    design_text = [
        {"text": sample_text(layer)[: layer.max_length or 64], "label": layer.label}
        for layer in sorted(plan.layers, key=lambda item: item.order)
        if layer.type == LayerType.TEXT
    ]
    for layer in plan.layers:
        if character and (layer.role == "base_character" or layer.role.startswith("part_")):
            continue
        if layer.role in ("subject_choice", character_graph.SLOT_ROLE):
            continue  # a subject is built after its scene; a slot only places a group
        base = prefix(layer.id)
        box = layer.box or canvas_box
        common: dict[str, Any] = {
            "layer_id": layer.id,
            "output_box": box.model_dump(),
            "params": {
                "layer": layer.model_dump(mode="json"),
                "reserved_regions": [r.model_dump(mode="json") for r in plan.reserved_regions],
            },
        }
        if layer.type in (LayerType.IMAGE, LayerType.CHOICE):
            if (
                layer.type == LayerType.CHOICE
                and sum(o.derivation == "master" for o in layer.options) != 1
            ):
                raise ValueError("choice_requires_one_master")
            if layer is bg_layer:
                master = character_graph.SCENE_MASTER
                parent = character_graph.BACKGROUND_CLEAN
            else:
                master = base + "-master"
                refs = source_keys
                guide: list[str] = []
                if layer.type == LayerType.IMAGE and any(
                    _overlaps(photo.box, box) for photo in photos if photo.box is not None
                ):
                    # Muse draws around our grey photo slots, so the art fits the photo boxes.
                    guide = [base + "-guide"]
                    add(
                        guide[0],
                        "photo_guide",
                        layer_id=layer.id,
                        output_role="guide",
                        output_box=box.model_dump(),
                    )
                task = add(
                    master,
                    "generate",
                    "muse",
                    layer_id=layer.id,
                    output_role="master",
                    output_box=box.model_dump(),
                    depends_on=[*guide, *refs],
                    # Guide first, then the example product images.
                    reference_task_keys=[*guide, *refs],
                    params={
                        "overlay": layer.role == "frame_overlay",
                        # The lettered layer draws the text where the text zones are.
                        "reserved_zones": [z for z in zones if z["kind"] != "text"]
                        if layer.id == carrier
                        else zones,
                        # The scene is drawn with the default subject in place.
                        **(
                            {"subject_in_scene": subject_info}
                            if layer.id == scene and subject_info
                            else {}
                        ),
                        **(
                            {"design_text": design_text}
                            if layer.id == carrier and not guide
                            else {}
                        ),
                        **mono_params,
                        **({"source_reference": True} if refs else {}),
                        **({"photo_guide": True} if guide else {}),
                        # The main image is drawn several times; Gemini keeps the best.
                        **({"candidates": 4} if layer.type == LayerType.IMAGE else {}),
                    },
                    prompt=compile(master, drafts[master], plan.art_direction).model_dump(),
                    budget_units=1,
                    qa=drafts[master].qa_expectations,
                )
                task.prompt = compile(task, drafts[master], plan.art_direction)
                parent = master
                if layer.id == carrier and not guide:
                    parent = base + "-text-erase"
                    add(
                        parent,
                        "generate",
                        "muse",
                        layer_id=layer.id,
                        depends_on=[master],
                        reference_task_keys=[master],
                        output_role="text_erased",
                        output_box=box.model_dump(),
                        params={"edit_mode": True, "candidates": 1, "text_erase_of": master},
                        prompt=GenerationPromptV1(
                            prompt=TEXT_ERASE_PROMPT,
                            prompt_version="text-erase.v1",
                            art_direction_hash=canonical_hash({"text": "erase"}),
                        ),
                        budget_units=1,
                    )
                if guide:
                    # Snap the drawn grey slots onto the real photo boxes (redraw if missing).
                    parent = base + "-fit"
                    add(
                        parent,
                        "fit_guide",
                        depends_on=[master, guide[0]],
                        input_task_keys=[master, guide[0]],
                        layer_id=layer.id,
                        output_role="fitted",
                        output_box=box.model_dump(),
                        max_attempts=2,
                        params={"regenerate_task_key": master},
                    )
            scene_inputs = [parent, master] if parent.endswith("-text-erase") else [parent]
            after: list[str] = []
            if layer.id == scene and subject_info:
                # The scene as drawn (default subject in place, lettering erased) is the base
                # of the subject layer; this edit removes the subject from it.
                scene_chain = scene_inputs
                add(
                    base + "-subject-erase",
                    "generate",
                    "muse",
                    layer_id=layer.id,
                    depends_on=[parent],
                    reference_task_keys=[parent],
                    output_role="subject_erased",
                    output_box=box.model_dump(),
                    params={"edit_mode": True, "candidates": 1, "subject_erase_of": parent},
                    prompt=GenerationPromptV1(
                        prompt=SUBJECT_ERASE_PROMPT.format(subject=subject_info["label"]),
                        prompt_version="subject-erase.v1",
                        art_direction_hash=canonical_hash({"subject": "erase"}),
                    ),
                    budget_units=1,
                )
                # The scene asset is the empty scene: erased lettering, erased subject.
                # The master separation says where the subject was: only that area of the
                # erase edit is taken (the rest of the scene keeps its own pixels).
                scene_inputs = [base + "-subject-erase", subject_info["separate"], *scene_inputs]
                parent = scene_inputs[0]
                after = [subject_info["layer"] + "-normalize"]
            if layer.role == "frame_overlay":
                # A frame, drawn on white: lift it off its backdrop.
                parent = base + "-clean"
                add(
                    parent,
                    "remove_bg",
                    depends_on=[master],
                    input_task_keys=[master],
                    output_role="cleaned",
                    **common,
                )
                scene_inputs = [parent]
            normalized = base + ("-align" if layer.role == "frame_overlay" else "-normalize")
            master_option = next((o.key for o in layer.options if o.derivation == "master"), None)
            overlay = layer.role == "frame_overlay"
            add(
                normalized,
                "align" if overlay else "normalize",
                # The scene waits for the master subject's layer: it is built from the same
                # (already checked) separation.
                depends_on=[*scene_inputs, *after],
                # Erased lettering: the full-size drawing with only its lettering replaced.
                input_task_keys=scene_inputs,
                option_key=master_option,
                output_role="asset",
                **(
                    common
                    if overlay
                    else _sheet_guard(common, master, [k for k in scene_inputs if k != master])
                ),
            )
            assets.append(normalized)
            for option in layer.options:
                if option.derivation == "master":
                    continue
                key = base + "-" + option.key
                if option.derivation == "recolor":
                    if option.color_hex is None:
                        raise ValueError("recolor_requires_target_color")
                    add(
                        key,
                        "recolor",
                        depends_on=[normalized],
                        input_task_keys=[normalized],
                        option_key=option.key,
                        output_role="asset",
                        **{**common, "params": {**common["params"], "color_hex": option.color_hex}},
                    )
                else:
                    own_master = key + "-master"
                    # A design switch draws each alternative on its own; other variants
                    # are edits of the master so they keep its look.
                    alone = layer.role == "design_choice" or layer.id == main_choice
                    looks_like = [normalized]
                    generated = add(
                        own_master,
                        "generate",
                        "muse",
                        layer_id=layer.id,
                        option_key=option.key,
                        depends_on=source_keys if alone else looks_like,
                        reference_task_keys=source_keys if alone else looks_like,
                        output_role="master",
                        output_box=box.model_dump(),
                        params={
                            "reserved_zones": zones,
                            **mono_params,
                            **({"source_reference": True} if alone and source_keys else {}),
                        },
                        prompt=compile(
                            own_master, drafts[own_master], plan.art_direction
                        ).model_dump(),
                        budget_units=1,
                    )
                    generated.prompt = compile(generated, drafts[own_master], plan.art_direction)
                    drawn_option = own_master
                    add(
                        key,
                        "normalize",
                        depends_on=[drawn_option],
                        input_task_keys=[drawn_option],
                        option_key=option.key,
                        output_role="asset",
                        **_sheet_guard(
                            common, own_master, [drawn_option] if drawn_option != own_master else []
                        ),
                    )
                assets.append(key)
        elif layer.type == LayerType.PHOTO:
            key = base + "-mask"
            add(key, "mask", output_role="mask", **common)
            assets.append(key)
        else:
            text_layers.append((base, common))
    for layer in subjects:
        scene_spec = next(item for item in plan.layers if item.id == scene)
        assets.extend(_subject_tasks(plan, layer, scene_spec, scene_chain, canvas_box, add))
    # Text is placed on the finished art: each text task waits for every drawn layer.
    drawn = list(assets)
    for base, common in text_layers:
        key = base + "-text-layout"
        add(
            key,
            "layout_only",
            output_role="text_layout",
            depends_on=drawn,
            **{**common, "params": {**common["params"], "place_text": True}},
        )
        assets.append(key)
    add(
        "mockup-base",
        "resolve_mockup",
        "storage",
        params={"strategy": "flat_artwork_only"},
        output_role="mockup",
    )
    assets.append("mockup-base")
    add(
        "compose-qa",
        "compose",
        depends_on=assets,
        input_task_keys=assets,
        output_role="qa_preview",
        output_box=canvas_box.model_dump(),
    )
    add(
        "visual-qa",
        "inspect",
        "gemini",
        depends_on=["compose-qa"],
        input_task_keys=["compose-qa"],
        output_role="visual_qa",
    )
    add(
        "export",
        "package",
        depends_on=["visual-qa"],
        input_task_keys=["visual-qa"],
        output_role="package",
    )
    _add_mockup_tasks(plan, source_image_ids, assets, add)
    muse_calls = sum(1 for t in tasks if t.provider == TaskProvider.MUSE)
    structlog.get_logger().info(
        "task_graph_compiled",
        muse_calls=muse_calls,
        member_slots=member_slots,
        total_tasks=len(tasks),
    )
    graph = TaskGraphV1(plan_hash=canonical_hash(plan.model_dump(mode="json")), tasks=tasks)
    validate_task_graph(graph, plan)
    return graph


def _subject_tasks(
    plan: ArtworkPlanV1,
    layer: LayerSpecV1,
    scene: LayerSpecV1,
    scene_chain: list[str],
    canvas_box: Box,
    add: Callable[..., TaskSpecV1],
) -> list[str]:
    """A swappable subject layer: whole-canvas layers separated from their option images.

    The master option is the scene as drawn (default subject in place); every other option
    is a Muse edit of it. Muse then isolates the element of each option image onto a flat key
    colour; code removes the key, registers the element onto its option image and keeps it.
    """
    base = prefix(layer.id)
    scene_base = prefix(scene.id)
    master = next(o for o in layer.options if o.derivation == "master")
    key_hex, key_name = separation_key(plan)
    common: dict[str, Any] = {
        "layer_id": layer.id,
        "output_box": canvas_box.model_dump(),
        "params": {
            "layer": layer.model_dump(mode="json"),
            "reserved_regions": [r.model_dump(mode="json") for r in plan.reserved_regions],
        },
    }
    # The scene as drawn (lettering erased): the option edits' base and the master option.
    start = scene_chain[0]
    keys: list[str] = []

    def element(option: ChoiceOptionV1) -> str:
        name = option.label
        if option.prompt_intent and option.prompt_intent.casefold() != option.label.casefold():
            name = f"{option.label} ({option.prompt_intent})"
        return name

    def separate(option: ChoiceOptionV1, image: str) -> str:
        """Muse isolates the option's element from its image onto the flat key colour."""
        key = base + "-" + option.key + "-separate"
        add(
            key,
            "generate",
            "muse",
            layer_id=layer.id,
            option_key=option.key,
            depends_on=[image],
            reference_task_keys=[image],
            output_role="separated",
            output_box=canvas_box.model_dump(),
            params={
                "edit_mode": True,
                "candidates": 1,
                "subject_separate_of": image,
                "key_hex": key_hex,
                "retry_suffix": SEPARATE_RETRY.format(element=option.label, key=key_name),
            },
            prompt=GenerationPromptV1(
                prompt=SEPARATE_PROMPT.format(element=option.label, key=key_name)[:3800],
                prompt_version="subject-separate.v3",
                art_direction_hash=canonical_hash({"subject": "separate", "key": key_hex}),
            ),
            budget_units=1,
        )
        return key

    # Everything built from the master separation is redone when it is drawn again.
    scene_followers = [
        scene_base + "-normalize",
        *(scene_base + "-" + o.key for o in scene.options if o.derivation == "recolor"),
    ]
    recolors = [base + "-" + o.key for o in layer.options if o.derivation == "recolor"]
    master_separate = separate(master, start)
    add(
        base + "-normalize",
        "separate_layer",
        depends_on=[master_separate, start],
        input_task_keys=[master_separate, start],
        option_key=master.key,
        output_role="asset",
        max_attempts=SEPARATE_ATTEMPTS,
        **{
            **common,
            "params": {
                **common["params"],
                "key_hex": key_hex,
                "regenerate_task_key": master_separate,
                "regenerate_also": [*scene_followers, *recolors],
            },
        },
    )
    keys.append(base + "-normalize")
    for option in layer.options:
        if option.derivation == "master":
            continue
        key = base + "-" + option.key
        if option.derivation == "recolor":
            if option.color_hex is None:
                raise ValueError("recolor_requires_target_color")
            add(
                key,
                "recolor",
                depends_on=[base + "-normalize"],
                input_task_keys=[base + "-normalize"],
                option_key=option.key,
                output_role="asset",
                **{**common, "params": {**common["params"], "color_hex": option.color_hex}},
            )
            keys.append(key)
            continue
        edit = key + "-master"
        add(
            edit,
            "generate",
            "muse",
            layer_id=layer.id,
            option_key=option.key,
            depends_on=[start],
            reference_task_keys=[start],
            output_role="master",
            output_box=canvas_box.model_dump(),
            params={"edit_mode": True, "candidates": 1, "subject_swap_of": start},
            prompt=GenerationPromptV1(
                prompt=SUBJECT_SWAP_PROMPT.format(subject=master.label, option=element(option))[
                    :3800
                ],
                prompt_version="subject-swap.v1",
                art_direction_hash=canonical_hash({"subject": "swap"}),
            ),
            budget_units=1,
        )
        isolated = separate(option, edit)
        add(
            key,
            "separate_layer",
            depends_on=[isolated, edit],
            input_task_keys=[isolated, edit],
            option_key=option.key,
            output_role="asset",
            max_attempts=SEPARATE_ATTEMPTS,
            **{
                **common,
                "params": {
                    **common["params"],
                    "key_hex": key_hex,
                    "regenerate_task_key": isolated,
                },
            },
        )
        keys.append(key)
    return keys


def _add_mockup_tasks(
    plan: ArtworkPlanV1,
    source_image_ids: Sequence[UUID | str],
    assets: list[str],
    add: Callable[..., TaskSpecV1],
) -> None:
    """Realistic mockups on a source photo. Advisory: nothing else depends on these tasks."""
    spec = plan.product_mockup
    if spec is None or not spec.usable or spec.box is None:
        return
    if not 0 < spec.photo_number <= len(source_image_ids):
        return
    box = spec.box.model_dump()
    shared: dict[str, Any] = {
        "advisory": True,
        "product_image_id": str(source_image_ids[spec.photo_number - 1]),
        "box": box,
        "technique": spec.technique,
        "color_hex": spec.color_hex,
        "shape": spec.shape,
        "corner_radius": spec.corner_radius,
        "coverage": spec.coverage,
        "quad": spec.quad,
        "edge_hex": spec.edge_hex,
        "gloss": spec.gloss,
    }
    add(
        "mockup-crop",
        "mockup_crop",
        params={**shared, "margin": 0.35},
        output_role="mockup_source",
    )
    technique = "decorative" if spec.technique == "other" else spec.technique
    add(
        "mockup-clean",
        "generate",
        "muse",
        depends_on=["mockup-crop"],
        reference_task_keys=["mockup-crop"],
        output_role="mockup_clean",
        params={"advisory": True, "edit_mode": True, "candidates": 1},
        prompt=GenerationPromptV1(
            prompt=MOCKUP_REMOVE_OBJECT_PROMPT
            if spec.coverage == "outline"
            else MOCKUP_CLEAN_PROMPT.format(technique=technique),
            prompt_version="mockup-blank.v1",
            art_direction_hash=canonical_hash({"mockup": "clean"}),
        ),
        budget_units=1,
    )
    layer_assets = [key for key in assets if key != "mockup-base"]
    add(
        "mockup-compose",
        "mockup_compose",
        depends_on=["mockup-clean", "mockup-crop", *layer_assets],
        input_task_keys=["mockup-clean", "mockup-crop"],
        option_key="photo",
        output_role="mockup",
        # A blank that still shows the old print is drawn again (Gemini checks it first).
        max_attempts=3,
        params={
            **shared,
            "max_mockups": MAX_MOCKUPS,
            "blank_review_of": "mockup-clean",
            "regenerate_task_key": "mockup-clean",
        },
    )


def validate_task_graph(graph: TaskGraphV1, plan: ArtworkPlanV1) -> None:
    graph.validate_graph(plan)
    layers = {layer.id: layer for layer in plan.layers}
    for task in graph.tasks:
        layer = layers.get(task.layer_id) if task.layer_id else None
        if (
            layer
            and task.option_key
            and task.option_key not in {option.key for option in layer.options}
        ):
            raise ValueError("unknown plan option")
        if layer and layer.type == LayerType.PHOTO and task.operation == "generate":
            raise ValueError("photo layers must never generate images")


def persist_task_graph(session: Session, plan_id: UUID, graph: TaskGraphV1) -> list[UUID]:
    row = session.scalar(select(ArtworkPlan).where(ArtworkPlan.id == plan_id).with_for_update())
    if row is None or row.plan_hash != graph.plan_hash:
        raise ValueError("plan_hash_mismatch")
    # Tasks carry the plan's revision: executor, retry and API read tasks of plan.revision.
    revision = row.revision
    validate_task_graph(graph, ArtworkPlanV1.model_validate(row.plan))
    existing = {
        task.task_key: task
        for task in session.scalars(
            select(ArtworkTask).where(
                ArtworkTask.plan_id == plan_id, ArtworkTask.revision == revision
            )
        )
    }
    ids: list[UUID] = []
    for spec in graph.tasks:
        request_hash = canonical_hash(
            {
                "plan_hash": graph.plan_hash,
                "task": spec.model_dump(mode="json"),
                "provider_config_revision": PROVIDER_CONFIG_REVISION,
            }
        )
        if spec.task_key in existing:
            task = existing[spec.task_key]
            if task.request_hash != request_hash:
                raise ValueError("immutable_task_request_changed")
        else:
            task = ArtworkTask(
                plan_id=plan_id,
                task_key=spec.task_key,
                revision=revision,
                operation=spec.operation.value,
                provider=spec.provider.value,
                layer_id=spec.layer_id,
                option_key=spec.option_key,
                depends_on=spec.depends_on,
                spec=spec.model_dump(mode="json"),
                request_hash=request_hash,
                state="waiting_dependencies" if spec.depends_on else "queued",
                max_attempts=spec.max_attempts,
            )
            session.add(task)
            session.flush()
        ids.append(task.id)
    return ids
