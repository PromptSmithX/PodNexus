"""Deterministic code auto-repairs for LayerPlanDraftV1 before build_plan."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.artwork.contracts import (
    DraftLayerV1,
    LayerPlanDraftV1,
    LayerType,
    NormBox,
    repair_choice,
    to_key,
)
from app.artwork.fonts_registry import APPROVED_FONTS
from app.artwork.plan_review import WORD_FIELD_TYPES

MIN_BOX_SIZE = 0.01
DEFAULT_FONT_ID = "geist-regular"


def _clamp_box(box: NormBox | None) -> NormBox | None:
    if box is None:
        return None
    x = max(0.0, min(1.0 - MIN_BOX_SIZE, float(box.x)))
    y = max(0.0, min(1.0 - MIN_BOX_SIZE, float(box.y)))
    w = max(MIN_BOX_SIZE, min(1.0 - x, float(box.w)))
    h = max(MIN_BOX_SIZE, min(1.0 - y, float(box.h)))
    return NormBox(x=round(x, 6), y=round(y, 6), w=round(w, 6), h=round(h, 6))


def _default_font_id(layers: list[DraftLayerV1]) -> str:
    for layer in layers:
        if layer.type == LayerType.TEXT and layer.font_id in APPROVED_FONTS:
            return layer.font_id
    return DEFAULT_FONT_ID


def _is_glyph_choice(layer: DraftLayerV1) -> bool:
    if layer.type != LayerType.CHOICE or layer.role in {"subject_choice", "member_slot"}:
        return False
    glyphs = [o for o in layer.options if len(o.label.strip()) == 1 and o.label.strip().isalnum()]
    return len(glyphs) >= 3 and len(glyphs) * 2 > len(layer.options)


def _is_phrase_choice(layer: DraftLayerV1, fields_by_key: dict[str, Any]) -> bool:
    if layer.type != LayerType.CHOICE or layer.role in {"subject_choice", "member_slot"}:
        return False
    field = fields_by_key.get(layer.source_field or "")
    picks_words = field is not None and field.type in WORD_FIELD_TYPES and not field.nested_keys
    box = layer.box
    strip = box is not None and box.h > 0 and box.w / box.h >= 4
    words = [len(o.label.split()) for o in layer.options if not o.color_hex]
    every = len(words) == len(layer.options) >= 2
    sentences = picks_words and every and min(words) >= 3
    return sentences or (strip and every and min(words) >= 2)


def repair_glyph_and_phrase_choices(
    draft: LayerPlanDraftV1,
    source_fields: Sequence[Any] | None = None,
) -> LayerPlanDraftV1:
    """Convert glyph_drawn and phrase_choice_drawn choice layers into text layers."""
    fields_by_key = {f.key: f for f in (source_fields or [])}
    font_id = _default_font_id(draft.layers)
    updated: list[DraftLayerV1] = []
    changed = False

    for layer in draft.layers:
        is_glyph = _is_glyph_choice(layer)
        is_phrase = not is_glyph and _is_phrase_choice(layer, fields_by_key)
        if not is_glyph and not is_phrase:
            updated.append(layer)
            continue

        changed = True
        labels = [o.label.strip() for o in layer.options if o.label.strip()]
        if is_glyph:
            max_len = max(1, min(3, max((len(lbl) for lbl in labels), default=1)))
            presets: list[str] = []
            default_val = None
        else:
            max_len = max(1, min(64, max((len(lbl) for lbl in labels), default=24)))
            presets = labels
            default_val = presets[0] if presets else None

        resolved_font = layer.font_id if layer.font_id in APPROVED_FONTS else font_id
        resolved_color = layer.color or "#000000"

        updated.append(
            layer.model_copy(
                update={
                    "type": LayerType.TEXT,
                    "options": [],
                    "presets": presets,
                    "default": default_val,
                    "max_length": max_len,
                    "font_id": resolved_font,
                    "color": resolved_color,
                }
            )
        )

    if not changed:
        return draft
    return draft.model_copy(update={"layers": updated})


def repair_member_groups(draft: LayerPlanDraftV1) -> LayerPlanDraftV1:
    """Auto-fix structural member group issues:
    1. Each member group with part_* layers (and no part_body) gets exactly one base_character.
    2. member_slot options naming groups with no layers are dropped (and default fixed);
       slots left with no options are dropped along with their name layers.
    """
    layers = list(draft.layers)
    type_labels = {to_key(m.key): m.label for m in draft.member_types}

    # Collect all group keys referenced by non-slot layers.
    groups_in_layers: list[str] = []
    for layer in layers:
        if layer.group and layer.role != "member_slot" and layer.group not in groups_in_layers:
            groups_in_layers.append(layer.group)

    # 1. Ensure each member group has at most one base_character, and add one if missing.
    to_drop_ids: set[str] = set()
    to_add: list[DraftLayerV1] = []
    for group in groups_in_layers:
        mine = [layer for layer in layers if layer.group == group and layer.role != "member_slot"]
        bases = [layer for layer in mine if layer.role == "base_character"]
        if len(bases) > 1:
            for extra in bases[1:]:
                to_drop_ids.add(extra.id)
        elif len(bases) == 0:
            has_part_body = any(layer.role == "part_body" for layer in mine)
            has_parts = any(layer.role.startswith("part_") for layer in mine)
            if has_parts and not has_part_body:
                ref_layer = mine[0]
                label = type_labels.get(group, group.replace("_", " "))
                base_id = to_key(f"{group}_base")
                existing_ids = {layer.id for layer in layers} | {layer.id for layer in to_add}
                if base_id in existing_ids:
                    base_id = to_key(f"{group}_base_character")
                to_add.append(
                    DraftLayerV1(
                        id=base_id,
                        type=LayerType.IMAGE,
                        role="base_character",
                        group=group,
                        label=f"{label} base",
                        framing=ref_layer.framing,
                        box=_clamp_box(ref_layer.box) or NormBox(x=0, y=0, w=1, h=1),
                        prompt_intent=f"a plain standing {label} mannequin, front-facing, full body",
                    )
                )

    if to_drop_ids or to_add:
        layers = [layer for layer in layers if layer.id not in to_drop_ids]
        layers.extend(to_add)

    # 2. Validate member_slot options against groups that actually have layers.
    active_groups = {layer.group for layer in layers if layer.group and layer.role != "member_slot"}
    dropped_slot_ids: set[str] = set()
    cleaned_layers: list[DraftLayerV1] = []

    for layer in layers:
        if layer.role != "member_slot":
            cleaned_layers.append(layer)
            continue
        valid_opts = [o for o in layer.options if to_key(o.key) in active_groups]
        if not valid_opts:
            dropped_slot_ids.add(layer.id)
            continue
        new_default = layer.default
        valid_keys = {o.key for o in valid_opts}
        if new_default not in valid_keys:
            new_default = valid_opts[0].key
        cleaned_layers.append(
            layer.model_copy(update={"options": valid_opts, "default": new_default})
        )

    if dropped_slot_ids:
        cleaned_layers = [
            layer
            for layer in cleaned_layers
            if not (layer.type == LayerType.TEXT and layer.group in dropped_slot_ids)
        ]

    return draft.model_copy(update={"layers": cleaned_layers})


def repair_draft(
    draft: LayerPlanDraftV1,
    source_fields: Sequence[Any] | None = None,
) -> LayerPlanDraftV1:
    """Apply deterministic code repairs to a LayerPlanDraftV1 before build_plan."""
    draft = repair_glyph_and_phrase_choices(draft, source_fields)
    draft = repair_member_groups(draft)

    repaired_layers: list[DraftLayerV1] = []
    for layer in draft.layers:
        d: dict[str, Any] = layer.model_dump()
        if layer.box is not None:
            clamped = _clamp_box(layer.box)
            d["box"] = clamped.model_dump() if clamped is not None else None
        if layer.type == LayerType.CHOICE:
            repair_choice(d, draft=True)
            if not d.get("options"):
                # Drop choice layers that still have no options.
                continue
        elif layer.type == LayerType.IMAGE:
            if not (d.get("prompt_intent") or "").strip():
                # Drop image layers missing required prompt_intent.
                continue
        repaired_layers.append(DraftLayerV1.model_validate(d))

    if not repaired_layers:
        return draft
    return draft.model_copy(update={"layers": repaired_layers})
