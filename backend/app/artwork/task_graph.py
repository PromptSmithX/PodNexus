"""Compile immutable, validated tasks; persist without resetting existing work."""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.artwork import character_graph
from app.artwork.contracts import (
    ArtworkPlanV1,
    Box,
    LayerType,
    PromptSetDraftV1,
    TaskGraphV1,
    TaskSpecV1,
)
from app.artwork.prompt_compiler import canonical_hash, compile
from app.models import ArtworkPlan, ArtworkTask

PROVIDER_CONFIG_REVISION = "layer-first.v1"


def prefix(layer_id: str) -> str:
    return {"background": "bg", "frame-overlay": "frame"}.get(layer_id, layer_id)


def generation_keys(plan: ArtworkPlanV1) -> list[str]:
    character = any(layer.role == "base_character" for layer in plan.layers)
    keys: list[str] = character_graph.generation_keys(plan) if character else []
    for layer in plan.layers:
        if character and (layer.role == "base_character" or layer.role.startswith("part_")):
            continue
        base = prefix(layer.id)
        if layer.type in (LayerType.IMAGE, LayerType.CHOICE):
            keys.append(base + "-master")
            keys.extend(
                base + "-" + option.key + "-master"
                for option in layer.options
                if option.derivation == "generate"
            )
    return keys


def _overlaps(a: Box, b: Box) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


def compile_task_graph(plan: ArtworkPlanV1, prompts: PromptSetDraftV1) -> TaskGraphV1:
    expected = generation_keys(plan)
    drafts = {draft.task_key: draft for draft in prompts.prompts}
    if len(drafts) != len(prompts.prompts) or set(drafts) != set(expected):
        raise ValueError("generation_prompt_keys_mismatch")
    tasks: list[TaskSpecV1] = []
    assets: list[str] = []
    character = any(layer.role == "base_character" for layer in plan.layers)
    if character:
        tasks, assets = character_graph.build(plan, drafts)
    canvas_box = Box(x=0, y=0, w=plan.canvas.width, h=plan.canvas.height)
    photos = [layer for layer in plan.layers if layer.type == LayerType.PHOTO]
    # The bottom-most art layer being a choice (no fixed image under it): its options are
    # whole alternative designs, drawn on their own rather than as edits of one master.
    art = sorted(
        (layer for layer in plan.layers if layer.type in (LayerType.IMAGE, LayerType.CHOICE)),
        key=lambda layer: layer.order,
    )
    main_choice = art[0].id if art and art[0].type == LayerType.CHOICE and not character else None
    zones = [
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

    def add(key: str, operation: str, provider: str = "cpu", **kwargs: object) -> TaskSpecV1:
        task = TaskSpecV1.model_validate(
            {"task_key": key, "operation": operation, "provider": provider, **kwargs}
        )
        tasks.append(task)
        return task

    for layer in plan.layers:
        if character and (layer.role == "base_character" or layer.role.startswith("part_")):
            continue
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
            master = base + "-master"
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
                depends_on=guide,
                reference_task_keys=guide,
                params={
                    "overlay": layer.role == "frame_overlay",
                    "reserved_zones": zones,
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
            if layer.role == "frame_overlay":
                parent = base + "-clean"
                add(
                    parent,
                    "remove_bg",
                    depends_on=[master],
                    input_task_keys=[master],
                    output_role="cleaned",
                    **common,
                )
            normalized = base + ("-align" if layer.role == "frame_overlay" else "-normalize")
            master_option = next((o.key for o in layer.options if o.derivation == "master"), None)
            add(
                normalized,
                "align" if layer.role == "frame_overlay" else "normalize",
                depends_on=[parent],
                input_task_keys=[parent],
                option_key=master_option,
                output_role="asset",
                **common,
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
                    generated = add(
                        own_master,
                        "generate",
                        "muse",
                        layer_id=layer.id,
                        option_key=option.key,
                        depends_on=[] if alone else [normalized],
                        reference_task_keys=[] if alone else [normalized],
                        output_role="master",
                        output_box=box.model_dump(),
                        params={"reserved_zones": zones},
                        prompt=compile(
                            own_master, drafts[own_master], plan.art_direction
                        ).model_dump(),
                        budget_units=1,
                    )
                    generated.prompt = compile(generated, drafts[own_master], plan.art_direction)
                    add(
                        key,
                        "normalize",
                        depends_on=[own_master],
                        input_task_keys=[own_master],
                        option_key=option.key,
                        output_role="asset",
                        **common,
                    )
                assets.append(key)
        elif layer.type == LayerType.PHOTO:
            key = base + "-mask"
            add(key, "mask", output_role="mask", **common)
            assets.append(key)
        else:
            key = base + "-text-layout"
            add(key, "layout_only", output_role="text_layout", **common)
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
    graph = TaskGraphV1(plan_hash=canonical_hash(plan.model_dump(mode="json")), tasks=tasks)
    validate_task_graph(graph, plan)
    return graph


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
