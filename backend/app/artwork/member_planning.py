"""Member-type products are planned in small calls: a skeleton, then one call per type.

The skeleton holds the shared layers, the member slots, the name layers and the list of
member types; each type's own layers (its base and parts, or its whole animals) come from
a call that sees only that type's source fields. Everything here is general: types and
fields come from the source form, never from code.
"""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

import structlog

from app.ai.base import AIProviderError
from app.artwork.character_graph import (
    GARMENT_STYLES,
    STYLE_CAPS,
    is_none_option,
    is_region,
    trim_part_options,
)
from app.artwork.contracts import (
    ChoiceOptionV1,
    DraftLayerV1,
    LayerPlanDraftV1,
    MemberGroupDraftV1,
    MemberTypeV1,
    to_key,
)
from app.artwork.prompts import layer_plan_v1

Structured = Callable[..., Awaitable[tuple[Any, str | None]]]
CONCURRENCY = 3
# A type's call that times out, is cut off or returns broken JSON is asked again on its own.
GROUP_ATTEMPTS = 2
RETRY_CODES = {"timeout", "output_truncated", "invalid_output", "unavailable", "rate_limited"}
# A balanced product, not a copy of the source form's every choice: the model picks the
# most wanted, clearly different options within these counts (code trims to the same caps).
OPTION_BUDGET = {
    "hair_shapes": STYLE_CAPS["hair"],
    "garment_shapes": GARMENT_STYLES,
    "other_part_shapes": 4,
    "colours_per_part": 6,
    "animal_kinds": 8,
}


logger = structlog.get_logger()


def is_member_layer(layer: DraftLayerV1) -> bool:
    """A layer drawn per member type (its base or a part); names and slots stay in the skeleton."""
    return bool(layer.group) and (layer.role == "base_character" or layer.role.startswith("part_"))


def split_draft(draft: LayerPlanDraftV1) -> tuple[LayerPlanDraftV1, dict[str, list[DraftLayerV1]]]:
    """The skeleton (no member layers) and each type's layers."""
    groups: dict[str, list[DraftLayerV1]] = {}
    shared = []
    for layer in draft.layers:
        if is_member_layer(layer) and layer.group:
            groups.setdefault(layer.group, []).append(layer)
        else:
            shared.append(layer)
    return draft.model_copy(update={"layers": shared}), groups


def merge_draft(
    skeleton: LayerPlanDraftV1, groups: dict[str, list[DraftLayerV1]]
) -> LayerPlanDraftV1:
    layers = [*skeleton.layers, *(layer for group in groups.values() for layer in group)]
    return skeleton.model_copy(update={"layers": layers})


def unique_types(skeleton: LayerPlanDraftV1) -> list[MemberTypeV1]:
    seen: dict[str, MemberTypeV1] = {}
    for member in skeleton.member_types:
        seen.setdefault(member.key, member)
    return list(seen.values())


def group_payload(
    data: dict[str, Any], skeleton: LayerPlanDraftV1, member: MemberTypeV1
) -> dict[str, Any]:
    """What one type's call sees: its own fields and the style, never the whole form."""
    fields = set(member.source_fields)
    return {
        "idea": data.get("idea"),
        "market": data.get("market"),
        "art_direction": skeleton.art_direction.model_dump(mode="json"),
        "member_type": {"key": member.key, "label": member.label, "kind": member.kind},
        "source_personalization": [
            f for f in data.get("source_personalization", []) if f.get("key") in fields
        ],
        "canvas_aspect": data.get("canvas_aspect"),
        "personalization_profile": data.get("personalization_profile"),
        "source_images": data.get("source_images"),
        "option_budget": OPTION_BUDGET,
    }


def pair_colours(layer: Any) -> Any:
    """The model lists each shape and each colour once; every kept shape gets every colour
    (keyed <shape>-<colour>), so a call's output grows with shapes + colours, not their product."""
    if not layer.role.startswith("part_") or layer.type != "choice" or is_region(layer):
        return layer
    drawn = [
        o for o in layer.options if o.derivation in {"master", "generate"} and not is_none_option(o)
    ]
    plain = [
        o
        for o in layer.options
        if o.derivation == "recolor"
        and o.color_hex
        and not any(o.key.startswith(d.key + "-") for d in drawn)
    ]
    if not drawn or not plain:
        return layer
    combos = [
        ChoiceOptionV1(
            key=to_key(f"{d.key}-{c.key}"),
            label=f"{d.label} {c.label}"[:40],
            color_hex=c.color_hex,
            derivation="recolor",
        )
        for d in drawn
        for c in plain
    ]
    options = [o for o in layer.options if o not in plain]
    seen = {o.key for o in options}
    for combo in combos:
        if combo.key not in seen:
            seen.add(combo.key)
            options.append(combo)
    return layer.model_copy(update={"options": options})


def merge_member_layers(member: MemberTypeV1, layers: list[DraftLayerV1]) -> list[DraftLayerV1]:
    """Force the type's key, keep ids unique across types and apply the owner option caps."""
    merged: list[DraftLayerV1] = []
    for layer in layers:
        ident = layer.id if layer.id.startswith(member.key + "-") else f"{member.key}-{layer.id}"
        layer = layer.model_copy(update={"group": member.key, "id": to_key(ident)})
        trimmer: Any = trim_part_options  # reads only role, type and options (as a draft has)
        merged.append(pair_colours(trimmer(layer)))
    return merged


def _mentions(text: str, word: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", text) is not None


def route_issues(
    issues: list[str],
    members: list[MemberTypeV1],
    groups: dict[str, list[DraftLayerV1]],
) -> tuple[list[str], dict[str, list[str]]]:
    """Issues about a type's fields or layers go to that type; the rest are the skeleton's."""
    skeleton_issues: list[str] = []
    by_type: dict[str, list[str]] = {}
    for issue in issues:
        hit = False
        for member in members:
            words = [
                f"group {member.key}",
                *member.source_fields,
                *(layer.id for layer in groups.get(member.key, [])),
            ]
            if any(_mentions(issue, word) for word in words):
                by_type.setdefault(member.key, []).append(issue)
                hit = True
        if not hit:
            skeleton_issues.append(issue)
    return skeleton_issues, by_type


async def plan_members(
    structured: Structured,
    modules: list[str],
    data: dict[str, Any],
    *,
    previous: LayerPlanDraftV1 | None = None,
    issues: list[str] | None = None,
) -> tuple[LayerPlanDraftV1, str | None]:
    """Skeleton call, then one call per member type; with ``previous`` and ``issues`` only
    the part of the plan the issues concern is planned again."""
    system = layer_plan_v1.compose([m for m in modules if m != "character_parts"])
    model: str | None = None
    groups: dict[str, list[DraftLayerV1]] = {}
    by_type: dict[str, list[str]] = {}
    if previous is None:
        skeleton, model = await structured(LayerPlanDraftV1, system, data)
    else:
        skeleton, groups = split_draft(previous)
        skeleton_issues, by_type = route_issues(list(issues or []), unique_types(skeleton), groups)
        if skeleton_issues:
            skeleton, model = await structured(
                LayerPlanDraftV1,
                system
                + "\nYour previous skeleton broke these rules; return the corrected skeleton "
                "(still no member-type layers; keep every member_slot and name layer and "
                "member_types unless a rule says otherwise): " + json.dumps(skeleton_issues),
                {**data, "previous_plan": skeleton.model_dump(mode="json")},
            )
    members = unique_types(skeleton)
    logger.info(
        "member_plan_skeleton",
        member_types=[(m.key, m.kind, len(m.source_fields)) for m in members],
        slots=[layer.id for layer in skeleton.layers if layer.role == "member_slot"],
        layers=[(layer.id, layer.role, layer.type.value) for layer in skeleton.layers],
    )
    # A type that was dropped loses its layers; a new or flagged one is planned now.
    groups = {key: layers for key, layers in groups.items() if key in {m.key for m in members}}
    todo = [m for m in members if m.key not in groups or m.key in by_type]
    limit = asyncio.Semaphore(CONCURRENCY)

    async def one(member: MemberTypeV1) -> tuple[str, list[DraftLayerV1]]:
        payload = group_payload(data, skeleton, member)
        text = layer_plan_v1.GROUP_SYSTEM + "\n" + layer_plan_v1.GROUP_PARTS
        if member.key in by_type:
            text += "\nYour previous layers broke these rules; return the corrected layers: " + (
                json.dumps(by_type[member.key])
            )
            payload["previous_layers"] = [
                layer.model_dump(mode="json") for layer in groups.get(member.key, [])
            ]
        async with limit:
            for attempt in range(1, GROUP_ATTEMPTS + 1):
                try:
                    drawn, _ = await structured(MemberGroupDraftV1, text, payload)
                    break
                except Exception as exc:
                    code = getattr(exc, "code", type(exc).__name__)
                    logger.warning(
                        "member_plan_group_failed",
                        key=member.key,
                        fields=len(member.source_fields),
                        attempt=attempt,
                        error=code,
                        diagnostics=getattr(exc, "diagnostics", None),
                    )
                    if code not in RETRY_CODES or code == "quota":
                        raise
                    if attempt == GROUP_ATTEMPTS:
                        return member.key, []  # left out; the other types go on
        return member.key, merge_member_layers(member, drawn.layers)

    for key, layers in await asyncio.gather(*(one(m) for m in todo)):
        if not layers:
            groups.pop(key, None)
            continue
        groups[key] = layers
        logger.info("member_plan_group", key=key, layers=[(x.id, x.role) for x in layers])
    kept = [m for m in members if m.key in groups]
    if not kept:
        raise AIProviderError("invalid_output", diagnostics=["member_types: no type was planned"])
    if len(kept) < len(members):
        logger.warning(
            "member_types_left_out", keys=[m.key for m in members if m.key not in groups]
        )
        skeleton = drop_types(skeleton, {m.key for m in kept})
    ordered = {m.key: groups[m.key] for m in kept}
    return merge_draft(skeleton, ordered), model


def drop_types(skeleton: LayerPlanDraftV1, keep: set[str]) -> LayerPlanDraftV1:
    """Remove left-out member types from the type list and from every slot's options."""
    layers = []
    for layer in skeleton.layers:
        if layer.role == "member_slot":
            options = [o for o in layer.options if o.key in keep]
            if not options:
                continue
            if not any(o.derivation == "master" for o in options):
                options[0] = options[0].model_copy(update={"derivation": "master"})
            default = layer.default if layer.default in {o.key for o in options} else options[0].key
            layer = layer.model_copy(update={"options": options, "default": default})
        layers.append(layer)
    return skeleton.model_copy(
        update={
            "layers": layers,
            "member_types": [m for m in skeleton.member_types if m.key in keep],
        }
    )
