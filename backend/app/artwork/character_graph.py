"""Character branch of the existing DAG; all edits reference the owned base only."""

from typing import Any

from app.artwork.contracts import (
    ArtworkPlanV1,
    Box,
    GenerationPromptV1,
    LayerSpecV1,
    TaskPromptDraftV1,
    TaskSpecV1,
)
from app.artwork.prompt_compiler import canonical_hash, compile

BASE = "base-character-master"
PROBES = {
    "hair": "Paint all existing hair solid flat pure green (#00FF00), keeping the exact same hair shape.",
    "skin": "Paint all visible skin (face, ears, neck, hands) solid flat pure green (#00FF00); keep eyes, eyebrows, mouth and hair.",
}


def arrange_layers(layers: list[LayerSpecV1]) -> list[LayerSpecV1]:
    bases = [layer for layer in layers if layer.role == "base_character"]
    if not bases:
        return layers
    if len(bases) != 1:
        raise ValueError("character_requires_one_base")
    base = bases[0]
    ranks = {
        role: index
        for index, role in enumerate(
            (
                "base_character",
                "part_skin",
                "part_bottom",
                "part_top",
                "part_hair",
                "part_eyes",
                "part_glasses",
                "part_accessory",
            ),
            1,
        )
    }
    ordered = sorted(
        layers,
        key=lambda layer: (
            10
            if layer.type == "text"
            else ranks.get(layer.role, 9 if layer.role.startswith("part_") else 0)
        ),
    )
    return [
        layer.model_copy(
            update={
                "order": order,
                **(
                    {"box": base.box, "framing": base.framing}
                    if layer.role.startswith("part_")
                    else {}
                ),
            }
        )
        for order, layer in enumerate(ordered, 1)
    ]


def generation_keys(plan: ArtworkPlanV1) -> list[str]:
    keys = [BASE]
    for layer in plan.layers:
        if layer.role.startswith("part_") and layer.role != "part_skin":
            if any(o.derivation == "master" for o in layer.options):
                keys.append(layer.id + "-master")
            keys.extend(
                layer.id + "-" + o.key + "-master"
                for o in layer.options
                if o.derivation == "generate"
            )
    return keys


def build(
    plan: ArtworkPlanV1, drafts: dict[str, TaskPromptDraftV1]
) -> tuple[list[TaskSpecV1], list[str]]:
    tasks: list[TaskSpecV1] = []
    assets: list[str] = []
    base = next(layer for layer in plan.layers if layer.role == "base_character")
    box = base.box or Box(x=0, y=0, w=plan.canvas.width, h=plan.canvas.height)

    def add(key: str, op: str, parents: list[str] | None = None, **kwargs: Any) -> TaskSpecV1:
        task = TaskSpecV1.model_validate(
            dict(
                task_key=key,
                operation=op,
                provider="muse" if op == "generate" else "cpu",
                depends_on=parents or [],
                input_task_keys=[] if op == "generate" else parents or [],
                **kwargs,
            )
        )
        tasks.append(task)
        return task

    def generate(
        key: str,
        draft: TaskPromptDraftV1,
        *,
        layer_id: str | None = None,
        option_key: str | None = None,
        part: str | None = None,
        role: str = "master",
    ) -> None:
        refs = [BASE] if part else []
        task = add(
            key,
            "generate",
            refs,
            reference_task_keys=refs,
            layer_id=layer_id,
            option_key=option_key,
            output_role=role,
            output_box=box,
            params={"edit_part": bool(part), "part_kind": part},
            prompt=GenerationPromptV1(
                prompt=draft.prompt,
                prompt_version="pending-compile",
                art_direction_hash=canonical_hash(plan.art_direction.model_dump(mode="json")),
            ),
            budget_units=1,
        )
        task.prompt = compile(task, draft, plan.art_direction)

    generate(BASE, drafts[BASE], layer_id=base.id)
    for region, prompt in PROBES.items():
        probe = "probe-" + region
        generate(probe, TaskPromptDraftV1(task_key=probe, prompt=prompt), part=region, role=probe)
        add(region + "-region", "region_mask", [BASE, probe], output_role=region + "_region")
    cutout = "base-character-cutout"
    add(cutout, "base_cutout", [BASE, "hair-region"], layer_id=base.id, output_role="cutout")
    add(
        "base-character-normalize",
        "normalize",
        [cutout],
        layer_id=base.id,
        output_box=box,
        output_role="asset",
    )
    assets.append("base-character-normalize")
    for layer in plan.layers:
        if not layer.role.startswith("part_"):
            continue
        kind = layer.role.removeprefix("part_")
        part_box = layer.box or box
        x0 = max(0, (part_box.x - box.x) / box.w)
        y0 = max(0, (part_box.y - box.y) / box.h)
        x1 = min(1, (part_box.x + part_box.w - box.x) / box.w)
        y1 = min(1, (part_box.y + part_box.h - box.y) / box.h)
        zone = {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}
        styles = [o for o in layer.options if o.derivation in {"master", "generate"}]
        colors = [o for o in layer.options if o.derivation == "recolor"]
        if len(styles) > 12 or len({o.color_hex for o in colors}) > (6 if kind == "hair" else 8):
            raise ValueError("character_option_cap_exceeded")
        # First style uses the existing layer master prompt, preserving prompt contracts.
        if not styles:
            raise ValueError("character_requires_master_style")
        style_assets: dict[str, str] = {}
        for index, style in enumerate(styles):
            normalized = layer.id + "-" + style.key
            if kind == "skin":
                parent = layer.id + "-region-layer"
                if index:
                    raise ValueError("skin_styles_use_recolor")
                add(
                    parent,
                    "region_layer",
                    [BASE, "skin-region"],
                    layer_id=layer.id,
                    option_key=style.key,
                    output_role="region_layer",
                )
            else:
                master = (
                    layer.id + "-master" if style.derivation == "master" else normalized + "-master"
                )
                draft = drafts[master]
                if style.prompt_intent:
                    draft = draft.model_copy(update={"prompt": style.prompt_intent})
                generate(master, draft, layer_id=layer.id, option_key=style.key, part=kind)
                parent = normalized + "-extract"
                add(
                    parent,
                    "extract_overlay",
                    [BASE, master, "hair-region", "skin-region"],
                    layer_id=layer.id,
                    option_key=style.key,
                    output_role="overlay",
                    max_attempts=2,
                    params={
                        "part_kind": kind,
                        "zone_box_normalized": zone,
                        "regenerate_task_key": master,
                    },
                )
            add(
                normalized,
                "normalize",
                [parent],
                layer_id=layer.id,
                option_key=style.key,
                output_role="asset",
                output_box=box,
            )
            style_assets[style.key] = normalized
            assets.append(normalized)
        for color in colors:
            if not color.color_hex:
                raise ValueError("recolor_requires_target_color")
            # Combo keys identify their source style; plain colour keys use the master style.
            source = next(
                (key for key in style_assets if color.key.startswith(key + "-")), styles[0].key
            )
            key = layer.id + "-" + color.key
            add(
                key,
                "recolor",
                [style_assets[source]],
                layer_id=layer.id,
                option_key=color.key,
                output_role="asset",
                output_box=box,
                params={"color_hex": color.color_hex},
            )
            assets.append(key)
    return tasks, assets
