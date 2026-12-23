"""Character branch of the existing DAG; all edits reference the owned base only."""

from typing import Any

import structlog

from app.artwork.contracts import (
    ArtworkPlanV1,
    Box,
    GenerationPromptV1,
    LayerSpecV1,
    TaskPromptDraftV1,
    TaskSpecV1,
)
from app.artwork.prompt_compiler import canonical_hash, compile
from app.artwork.separation import (
    SEPARATE_ATTEMPTS,
    SEPARATE_PROMPT,
    SEPARATE_RETRY,
    separation_key,
)

# Bump when graph/layer logic changes so cached plans are not reused.
VERSION = "character-graph.v22"
BASE = "base-character-master"
SCENE_MASTER = "scene-master"
BACKGROUND_CLEAN = "background-clean"
BACKGROUND_CLEAN_PROMPT = (
    "Use the reference image as the exact base: same background, scene, framing, rendering style, "
    "colours and lighting. Remove every person, character and animal completely, with their cast "
    "shadows and reflections, and repaint what is behind and beneath them (ground, floor, "
    "surface, wall, scenery) so it continues naturally in the same style. Every other pixel "
    "stays identical. No new people, animals, objects, text or marks."
)
TYPE_MASTER_PROMPT = (
    "Use the reference image as the exact base: same background, framing, rendering style, "
    "colours, lighting and every other member. Replace ONLY the member in the {position} "
    "position with {target}, standing upright in full view from head to feet (or nose to tail) "
    "in that same spot, at natural scale and in the same style and lighting. Every other pixel "
    "stays identical. No new text or marks."
)
TYPE_MANNEQUIN_PROMPT = (
    "Use the reference image as the exact base: same scene, every other member, pose, framing, "
    "size and place. Change ONLY the {member} in the {position} position: remove every swappable "
    "part ({parts}). Keep face, skin, body shape, pose, size and position identical. Every other "
    "pixel stays identical. No new text or marks."
)
# The drawn character first; BASE is then the same character with the hair removed, so
# every hairstyle sits on a clean head (no old fringe showing under the new hair).
DRAFT = "base-character-draft"
BALD = (
    "Remove all of the character's hair completely: a smooth, clean, bald head with the "
    "same skin tone, no hairline, no stubble, no fringe."
)
# Parts that are not garments; every other part kind (top, bottom, shorts, underwear,
# dress, apron ...) is a garment: a plain underlayer the new option covers.
NON_GARMENT = {"hair", "skin", "eyes", "glasses", "accessory"}


def is_garment(kind: str) -> bool:
    return kind not in NON_GARMENT


def base_notes(layers: list[LayerSpecV1]) -> list[str]:
    """Base framing only for the parts customers choose, so options draw onto it."""
    kinds = {layer.role.removeprefix("part_"): layer for layer in layers}
    notes = []
    if "hair" in kinds:
        notes.append("very short neat cropped hair close to the head, no hat")
    if "glasses" in kinds:
        notes.append("no glasses")
    for kind, layer in kinds.items():
        if is_garment(kind) and layer.role.startswith("part_"):
            # A mannequin underlayer: every option is drawn over it and fully covers it, so
            # no option ever has to hide a longer or looser base garment.
            notes.append(
                f"a simple plain close-fitting {layer.label.lower()} (a basic neat top and "
                "slim trousers) in one flat neutral colour, no skirt, no loose fabric, no "
                "pattern or details"
            )
    if notes:
        notes.append(
            "all member types share one frame convention: full body, feet on the bottom edge of "
            "the frame, centred; an adult fills about 85% of the frame height, a child about 60%, "
            "a pet its natural size next to an adult"
        )
    return notes


MAX_STYLES = 12
# Owner decision 2026-12-16: fewer drawn options, each clean; colours stay unlimited
# because they are CPU recolors of a drawn option.
STYLE_CAPS = {"hair": 6}
GARMENT_STYLES = 4


def style_cap(kind: str) -> int:
    if kind in STYLE_CAPS:
        return STYLE_CAPS[kind]
    return GARMENT_STYLES if is_garment(kind) else MAX_STYLES


# Muse draws this many base candidates in one request; Gemini keeps the best one.
BASE_CANDIDATES = 4
MAX_COLORS = 72  # e.g. 12 hairstyles x 6 hair colours, all CPU recolors


def is_region(layer: LayerSpecV1) -> bool:
    """Skin is always colours of one region; eyes only when their options are colours
    (eye shapes or expressions are drawn edits like any other part)."""
    kind = layer.role.removeprefix("part_")
    if kind == "skin":
        return True
    others = [o for o in layer.options[1:] if not is_none_option(o)]
    return kind == "eyes" and all(o.derivation == "recolor" or bool(o.color_hex) for o in others)


NONE_WORDS = {"none", "no", "without", "nothing", "no-glasses", "no-accessory", "0"}


def is_none_option(option: Any) -> bool:
    """A "none" choice (e.g. no glasses) is an empty layer, never a Muse edit."""
    key = str(option.key).lower()
    label = str(option.label).strip().lower()
    return key in NONE_WORDS or label in NONE_WORDS or label.startswith("no ")


# "Keep only the skin" of a mannequin reads like a body request to image policies; naming
# the clothed figure's visible parts keeps the same region without that reading.
SKIN_REGION = "visible face, ears, neck and hands of the clothed figure (clothes, hair and shoes count as background)"


def region_element(layer: LayerSpecV1) -> str:
    """What a region separation keeps, in words an image model accepts."""
    if layer.role.removeprefix("part_") == "skin":
        return SKIN_REGION
    return layer.label.lower()


def trim_part_options(layer: LayerSpecV1) -> LayerSpecV1:
    """Keep the first drawn styles within the cap, and only colours of kept styles."""
    if not layer.role.startswith("part_") or layer.type != "choice" or is_region(layer):
        return layer
    cap = style_cap(layer.role.removeprefix("part_"))
    drawn = [
        o for o in layer.options if o.derivation in {"master", "generate"} and not is_none_option(o)
    ]
    kept = {o.key for o in drawn[:cap]}
    if len(drawn) <= cap:
        return layer
    first = (
        next(o.key for o in drawn if o.derivation == "master")
        if any(o.derivation == "master" for o in drawn)
        else drawn[0].key
    )
    kept.add(first)
    options = [
        o
        for o in layer.options
        if o.key in kept
        or is_none_option(o)
        or (
            o.derivation == "recolor"
            and (
                any(o.key.startswith(k + "-") for k in kept)
                or not any(o.key.startswith(d.key + "-") for d in drawn)
            )
        )
    ]
    default = layer.default if layer.default in {o.key for o in options} else first
    return layer.model_copy(update={"options": options, "default": default})


RANKS = {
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
SLOT_ROLE = "member_slot"
# Every member type is drawn in the same standard frame, so the composer can scale each
# group's stack into a slot box by one rule (and a small animal stays smaller than a person).
FRAME_NOTE = (
    "one single subject standing upright and facing the viewer, the whole body in full view "
    "from head to feet (or nose to tail), centered, with its lowest point touching the bottom "
    "edge of the frame"
)
FRAME_NOTE_PERSON = FRAME_NOTE + " and the top of the head close to the top edge"
FRAME_NOTE_SMALLER = (
    "drawn at its natural size next to the reference person, so a smaller animal fills only "
    "the lower part of the frame"
)
STYLE_NOTE = (
    "match the first reference image's rendering style, line work, colours, proportions and "
    "framing exactly, but it shows a different member: draw the member described, never a "
    "copy of the reference"
)


def is_group_layer(layer: LayerSpecV1) -> bool:
    """A layer that belongs to a member type: its base, or one of its parts."""
    return bool(getattr(layer, "group", None)) and (
        layer.role == "base_character" or layer.role.startswith("part_")
    )


def group_layers(layers: list[LayerSpecV1]) -> dict[str, list[LayerSpecV1]]:
    """Member-type layers by group, in order of first appearance."""
    groups: dict[str, list[LayerSpecV1]] = {}
    for layer in layers:
        if is_group_layer(layer) and layer.group:
            groups.setdefault(layer.group, []).append(layer)
    return groups


def has_character(plan: ArtworkPlanV1) -> bool:
    return any(layer.role == "base_character" or is_group_layer(layer) for layer in plan.layers)


def has_member_slots(plan: ArtworkPlanV1) -> bool:
    return any(layer.role == SLOT_ROLE for layer in plan.layers) and any(
        is_group_layer(layer) for layer in plan.layers
    )


def slots_ordered(plan: ArtworkPlanV1) -> list[LayerSpecV1]:
    """Member slots ordered left-to-right."""
    return sorted(
        (layer for layer in plan.layers if layer.role == SLOT_ROLE),
        key=lambda layer: (layer.box.x if layer.box else 0, layer.order),
    )


def slot_for_type(slots: list[LayerSpecV1], group: str) -> LayerSpecV1:
    """First slot whose default is `group`, else first slot offering `group`."""
    for slot in slots:
        default = slot.default or (slot.options[0].key if slot.options else "")
        if default == group:
            return slot
    for slot in slots:
        if any(o.key == group for o in slot.options):
            return slot
    return slots[0]


def slot_position_label(slots: list[LayerSpecV1], slot: LayerSpecV1) -> str:
    n = len(slots)
    if n <= 1:
        return "centre"
    idx = next((i for i, s in enumerate(slots) if s.id == slot.id), 0)
    if n == 2:
        return "left" if idx == 0 else "right"
    if n == 3:
        return ("left", "centre", "right")[idx]
    if idx == 0:
        return "far left"
    if idx == n - 1:
        return "far right"
    return f"position {idx + 1} of {n}"


def _member_description(group_key: str, members: list[LayerSpecV1]) -> str:
    base = next((layer for layer in members if layer.role == "base_character"), None)
    head = (
        (getattr(base, "prompt_intent", None) or base.label)
        if base
        else group_key.replace("-", " ")
    )
    part_bits: list[str] = []
    for layer in members:
        if not layer.role.startswith("part_") or not layer.options:
            continue
        default_key = layer.default or layer.options[0].key
        opt = next((o for o in layer.options if o.key == default_key), layer.options[0])
        if is_none_option(opt):
            continue
        part_bits.append(
            f"{(getattr(opt, 'prompt_intent', None) or opt.label)} {layer.label.lower()}"
        )
    return f"{head} ({', '.join(part_bits)})" if part_bits else head


def gkey(group: str | None, key: str) -> str:
    return f"{group}-{key}" if group else key


def base_key(group: str | None = None) -> str:
    return gkey(group, BASE)


def draft_key(group: str | None = None) -> str:
    return gkey(group, DRAFT)


def base_group(task_key: str) -> tuple[bool, str | None]:
    """(is a base-master key, its group) for a draft/base task key."""
    if task_key == BASE:
        return True, None
    if task_key.endswith("-" + BASE):
        return True, task_key.removesuffix("-" + BASE)
    return False, None


def arrange_layers(layers: list[LayerSpecV1]) -> list[LayerSpecV1]:
    if any(is_group_layer(layer) for layer in layers):
        return _arrange_groups(layers)
    bases = [layer for layer in layers if layer.role == "base_character"]
    if not bases:
        return layers
    if len(bases) != 1:
        raise ValueError("character_requires_one_base")
    base = bases[0]
    layers = [trim_part_options(layer) for layer in layers]
    ranks = RANKS
    ordered = sorted(
        layers,
        # Photos sit above the drawn art (which leaves their slots empty), frames above
        # photos, real text on top.
        key=lambda layer: (
            10
            if layer.type == "text"
            else 9.8
            if layer.role == "frame_overlay"
            else 9.5
            if layer.type == "photo"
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


def _arrange_groups(layers: list[LayerSpecV1]) -> list[LayerSpecV1]:
    """Member types: each group's stack ordered inside the group, every group layer on the
    same standard frame (the first person's base box), slots above the group layers."""
    layers = [trim_part_options(layer) for layer in layers]
    groups = list(group_layers(layers))
    frame_source = next(
        (layer for layer in layers if is_group_layer(layer) and layer.role == "base_character"),
        next(layer for layer in layers if is_group_layer(layer)),
    )

    def rank(layer: LayerSpecV1) -> tuple[float, int, float]:
        if is_group_layer(layer):
            assert layer.group
            return (1, groups.index(layer.group), RANKS.get(layer.role, 9))
        if layer.type == "text":
            return (10, 0, 0)
        if layer.role == "frame_overlay":
            return (9.8, 0, 0)
        if layer.type == "photo":
            return (9.5, 0, 0)
        if layer.role == SLOT_ROLE:
            return (2, 0, 0)
        return (0, 0, 0)

    ordered = sorted(layers, key=rank)
    return [
        layer.model_copy(
            update={
                "order": order,
                **(
                    {"box": frame_source.box, "framing": frame_source.framing}
                    if is_group_layer(layer)
                    else {}
                ),
            }
        )
        for order, layer in enumerate(ordered, 1)
    ]


def _drawn_styles(layer: LayerSpecV1) -> list[Any]:
    kind = layer.role.removeprefix("part_")
    drawn = [o for o in layer.options if o.derivation in {"master", "generate"}]
    return [o for o in drawn if not is_none_option(o)][: style_cap(kind)]


def _human_keys(g: str | None, layers: list[LayerSpecV1]) -> list[str]:
    keys = [base_key(g)]
    for layer in layers:
        if layer.role.startswith("part_") and layer.role != "part_skin":
            if is_region(layer):
                continue
            for o in _drawn_styles(layer):
                keys.append(
                    gkey(g, layer.id + "-master")
                    if o.derivation == "master"
                    else gkey(g, f"{layer.id}-{o.key}-master")
                )
    return keys


def pet_master(g: str | None, layer: LayerSpecV1, option_key: str) -> str:
    return gkey(g, f"{layer.id}-{option_key}-master")


def generation_keys(plan: ArtworkPlanV1) -> list[str]:
    if has_member_slots(plan):
        groups = group_layers(plan.layers)
        keys: list[str] = [SCENE_MASTER]
        for g, layers in groups.items():
            if any(layer.role == "base_character" for layer in layers):
                for layer in layers:
                    if (
                        layer.role.startswith("part_")
                        and layer.role != "part_skin"
                        and not is_region(layer)
                    ):
                        for o in _drawn_styles(layer):
                            if o.derivation != "master":
                                keys.append(gkey(g, f"{layer.id}-{o.key}-master"))
            else:
                for layer in layers:
                    if layer.role.startswith("part_"):
                        for idx, o in enumerate(_drawn_styles(layer)):
                            if idx > 0 and o.derivation != "master":
                                keys.append(pet_master(g, layer, o.key))
        return keys
    groups = group_layers(plan.layers)
    if not groups:
        return _human_keys(None, list(plan.layers))
    keys = []
    for g, layers in groups.items():
        if any(layer.role == "base_character" for layer in layers):
            keys += _human_keys(g, layers)
        else:
            keys += [
                pet_master(g, layer, o.key)
                for layer in layers
                if layer.role.startswith("part_")
                for o in _drawn_styles(layer)
            ]
    return keys


def build(
    plan: ArtworkPlanV1,
    drafts: dict[str, TaskPromptDraftV1],
    source_refs: list[str] | None = None,
) -> tuple[list[TaskSpecV1], list[str]]:
    tasks: list[TaskSpecV1] = []
    assets: list[str] = []
    groups = group_layers(plan.layers)
    if not groups:
        groups = {"": [layer for layer in plan.layers if layer.role == "base_character"]}
        groups[""] += [layer for layer in plan.layers if layer.role.startswith("part_")]
    full = Box(x=0, y=0, w=plan.canvas.width, h=plan.canvas.height)
    # The frame the current group is drawn in (set per group below).
    frame: dict[str, Box] = {"box": full}
    key_hex, key_name = separation_key(plan)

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
        base: str,
        grouped: bool,
        layer_id: str | None = None,
        option_key: str | None = None,
        part: str | None = None,
        role: str = "master",
        refs: list[str] | None = None,
        notes: list[str] | None = None,
        candidates: int = 1,
        sources: list[str] | None = None,
    ) -> None:
        refs = refs if refs is not None else ([base] if part else [])
        sources = sources or []
        task = add(
            key,
            "generate",
            [*refs, *sources],
            reference_task_keys=[*refs, *sources],
            layer_id=layer_id,
            option_key=option_key,
            output_role=role,
            output_box=frame["box"],
            params={"edit_part": bool(part), "part_kind": part}
            | ({"probe_of": refs[0]} if part and refs and (refs != [base] or grouped) else {})
            | ({"base_notes": notes} if notes is not None else {})
            | ({"candidates": candidates} if candidates > 1 else {})
            | ({"source_reference": True} if sources else {}),
            prompt=GenerationPromptV1(
                prompt=draft.prompt,
                prompt_version="pending-compile",
                art_direction_hash=canonical_hash(plan.art_direction.model_dump(mode="json")),
            ),
            budget_units=1,
        )
        task.prompt = compile(task, draft, plan.art_direction)

    def separate_edit(
        key: str,
        image: str,
        element: str,
        *,
        layer_id: str | None = None,
        option_key: str | None = None,
    ) -> str:
        """Muse keeps only ``element`` of ``image`` on the flat key colour (fixed prompt)."""
        add(
            key,
            "generate",
            [image],
            reference_task_keys=[image],
            layer_id=layer_id,
            option_key=option_key,
            output_role="separated",
            output_box=frame["box"],
            params={
                "edit_mode": True,
                "candidates": 1,
                "character_separate_of": image,
                "key_hex": key_hex,
                "retry_suffix": SEPARATE_RETRY.format(element=element, key=key_name),
            },
            prompt=GenerationPromptV1(
                prompt=SEPARATE_PROMPT.format(element=element, key=key_name)[:3800],
                prompt_version="character-separate.v1",
                art_direction_hash=canonical_hash({"character": "separate", "key": key_hex}),
            ),
            budget_units=1,
        )
        return key

    def lift(
        key: str,
        separated: str,
        image: str,
        *,
        layer_id: str,
        option_key: str | None,
        role: str,
        register_to: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Code keys the separation out and registers it onto ``image`` (and ``register_to``)."""
        parents = [separated, image] + ([register_to] if register_to else [])
        add(
            key,
            "separate_layer",
            parents,
            layer_id=layer_id,
            option_key=option_key,
            output_role=role,
            output_box=frame["box"],
            max_attempts=SEPARATE_ATTEMPTS,
            params={
                "key_hex": key_hex,
                "shadow": False,
                "regenerate_task_key": separated,
                **({"register_to": register_to} if register_to else {}),
            },
            **kwargs,
        )

    def recolors(
        g: str, layer: LayerSpecV1, colors: list[Any], style_assets: dict[str, str], first: str
    ) -> None:
        for color in colors:
            assert color.color_hex is not None
            # Combo keys identify their source style; plain colour keys use the master style.
            source = next((key for key in style_assets if color.key.startswith(key + "-")), first)
            key = gkey(g, layer.id + "-" + color.key)
            add(
                key,
                "recolor",
                [style_assets[source]],
                layer_id=layer.id,
                option_key=color.key,
                output_role="asset",
                output_box=frame["box"],
                params={"color_hex": color.color_hex, "recolor_mode": "lab"},
            )
            assets.append(key)

    def human(g: str, members: list[LayerSpecV1], style_ref: str | None) -> None:
        base = next(layer for layer in members if layer.role == "base_character")
        frame["box"] = base.box or full
        grouped = bool(g)
        BASEK, DRAFTK = base_key(g), draft_key(g)
        parts = [layer for layer in members if layer.role.startswith("part_")]
        notes = base_notes(parts)
        if grouped:
            notes += [FRAME_NOTE_PERSON] + ([STYLE_NOTE] if style_ref else [])
        refs = [style_ref] if style_ref else []
        sources = None if style_ref else source_refs
        base_draft = drafts[BASEK]
        if any(layer.role == "part_hair" for layer in members):
            generate(
                DRAFTK,
                base_draft.model_copy(update={"task_key": DRAFTK}),
                base=BASEK,
                grouped=grouped,
                layer_id=base.id,
                role="draft",
                notes=notes,
                candidates=BASE_CANDIDATES,
                refs=refs,
                sources=sources,
            )
            generate(
                BASEK,
                TaskPromptDraftV1(task_key=BASEK, prompt=BALD),
                base=BASEK,
                grouped=grouped,
                layer_id=base.id,
                part="hair",
                refs=[DRAFTK],
            )
        else:
            # No hair option: the drawn base is final (no bald step).
            generate(
                BASEK,
                base_draft,
                base=BASEK,
                grouped=grouped,
                layer_id=base.id,
                notes=notes,
                candidates=BASE_CANDIDATES,
                refs=refs,
                sources=sources,
            )
        # The whole drawn character on the key colour is the transparent base layer; skin
        # and every other part sits on it. Nothing here is cut by comparing pixels.
        base_separate = separate_edit(
            gkey(g, "base-character-separate"), BASEK, "whole character", layer_id=base.id
        )
        base_normalize = gkey(g, "base-character-normalize")
        lift(
            base_normalize,
            base_separate,
            BASEK,
            layer_id=base.id,
            option_key=None,
            role="asset",
        )
        assets.append(base_normalize)
        for layer in parts:
            kind = layer.role.removeprefix("part_")
            # Lenient caps: keep the first options instead of rejecting the whole plan.
            lifted = is_region(layer)
            if lifted:
                # One separated region; every other option is a colour of it. A colour the
                # plan gave no hex for is dropped, never invented.
                first, rest = layer.options[0], layer.options[1:]
                styles = [first]
                colors = [o for o in rest if o.color_hex][:MAX_COLORS]
                for dropped in (o for o in rest if not o.color_hex):
                    structlog.get_logger().warning(
                        "character_colour_without_hex", layer=layer.id, option=dropped.key
                    )
            else:
                styles = [o for o in layer.options if o.derivation in {"master", "generate"}][
                    : style_cap(kind)
                ]
                colors = [o for o in layer.options if o.derivation == "recolor" and o.color_hex][
                    :MAX_COLORS
                ]
            if not styles:
                continue  # nothing to draw for this layer; it simply has no generated asset
            style_assets: dict[str, str] = {}
            for style in styles:
                normalized = gkey(g, layer.id + "-" + style.key)
                if lifted:
                    region = separate_edit(
                        gkey(g, layer.id + "-region-separate"),
                        BASEK,
                        region_element(layer),
                        layer_id=layer.id,
                        option_key=style.key,
                    )
                    lift(
                        normalized,
                        region,
                        BASEK,
                        layer_id=layer.id,
                        option_key=style.key,
                        role="asset",
                    )
                else:
                    if is_none_option(style):
                        parent = normalized + "-empty"
                        add(
                            parent,
                            "region_layer",
                            [BASEK],
                            layer_id=layer.id,
                            option_key=style.key,
                            output_role="region_layer",
                            params={"empty": True},
                        )
                        review: dict[str, Any] = {}
                    else:
                        master = gkey(
                            g,
                            layer.id + "-master"
                            if style.derivation == "master"
                            else f"{layer.id}-{style.key}-master",
                        )
                        # Gemini's (reviewed, possibly repaired) draft is the edit text; the
                        # plan option concept is only its input, never substituted afterwards.
                        generate(
                            master,
                            drafts[master],
                            base=BASEK,
                            grouped=grouped,
                            layer_id=layer.id,
                            option_key=style.key,
                            part=kind,
                        )
                        separated = separate_edit(
                            normalized + "-separate",
                            master,
                            f"{layer.label.lower()} ({style.label})",
                            layer_id=layer.id,
                            option_key=style.key,
                        )
                        parent = normalized + "-layer"
                        lift(
                            parent,
                            separated,
                            master,
                            layer_id=layer.id,
                            option_key=style.key,
                            role="overlay",
                            register_to=BASEK,
                        )
                        # Gemini judges the option stacked on the base; a defect redraws the
                        # option (its master), which redraws the separation and the layer.
                        review = {
                            "max_attempts": 3,
                            "params": {
                                "part_review_of": parent,
                                "part_kind": kind,
                                "layer_label": layer.label,
                                "option_intent": style.prompt_intent or style.label,
                                "regenerate_task_key": master,
                                "regenerate_also": [separated, parent],
                                **({"part_review_base": base_normalize} if grouped else {}),
                            },
                        }
                    add(
                        normalized,
                        "normalize",
                        [parent],
                        layer_id=layer.id,
                        option_key=style.key,
                        output_role="asset",
                        output_box=frame["box"],
                        **review,
                    )
                style_assets[style.key] = normalized
                assets.append(normalized)
            recolors(g, layer, colors, style_assets, styles[0].key)

    def pet(g: str, members: list[LayerSpecV1], style_ref: str | None) -> str | None:
        """A whole-animal group: every option is a standalone drawing, separated onto the key
        colour; nothing is registered onto a base character."""
        first_master: str | None = None
        for layer in (layer for layer in members if layer.role.startswith("part_")):
            frame["box"] = layer.box or full
            notes = [FRAME_NOTE]
            if style_ref:
                notes += [FRAME_NOTE_SMALLER, STYLE_NOTE]
            style_assets: dict[str, str] = {}
            styles = _drawn_styles(layer)
            for style in styles:
                master = pet_master(g, layer, style.key)
                generate(
                    master,
                    drafts[master],
                    base=master,
                    grouped=True,
                    layer_id=layer.id,
                    option_key=style.key,
                    notes=notes,
                    refs=[style_ref] if style_ref else [],
                    sources=None if style_ref else source_refs,
                )
                first_master = first_master or master
                separated = separate_edit(
                    gkey(g, f"{layer.id}-{style.key}-separate"),
                    master,
                    f"{layer.label.lower()} ({style.label})",
                    layer_id=layer.id,
                    option_key=style.key,
                )
                key = gkey(g, f"{layer.id}-{style.key}")
                lift(
                    key,
                    separated,
                    master,
                    layer_id=layer.id,
                    option_key=style.key,
                    role="asset",
                )
                style_assets[style.key] = key
                assets.append(key)
            if styles:
                colors = [o for o in layer.options if o.derivation == "recolor" and o.color_hex]
                recolors(g, layer, colors[:MAX_COLORS], style_assets, styles[0].key)
        return first_master

    style_ref: str | None = None
    # People first: the first person's base is the style reference of every later group.
    ordered = sorted(
        groups.items(), key=lambda item: all(x.role != "base_character" for x in item[1])
    )
    for g, members in ordered:
        if any(layer.role == "base_character" for layer in members):
            human(g, members, style_ref)
            style_ref = style_ref or base_key(g or None)
        else:
            first_master = pet(g, members, style_ref)
            style_ref = style_ref or first_master
    return tasks, assets


def build_scene_members(
    plan: ArtworkPlanV1,
    drafts: dict[str, TaskPromptDraftV1],
    source_refs: list[str] | None = None,
    *,
    bg_layer: LayerSpecV1 | None = None,
    zones: list[dict[str, Any]] | None = None,
    mono_params: dict[str, Any] | None = None,
) -> tuple[list[TaskSpecV1], list[str]]:
    """Build scene-master, background-clean, per-type masters and separations for member slots."""
    tasks: list[TaskSpecV1] = []
    assets: list[str] = []
    groups = group_layers(plan.layers)
    slots = slots_ordered(plan)
    full = Box(x=0, y=0, w=plan.canvas.width, h=plan.canvas.height)
    key_hex, key_name = separation_key(plan)
    sources = list(source_refs or [])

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

    scene_slots_info = []
    for slot in slots:
        default_key = slot.default or (slot.options[0].key if slot.options else "")
        members = groups.get(default_key, [])
        scene_slots_info.append(
            {
                "slot_id": slot.id,
                "position": slot_position_label(slots, slot),
                "default_type": default_key,
                "description": _member_description(default_key, members)
                if members
                else default_key,
            }
        )

    scene_draft = drafts[SCENE_MASTER]
    scene_task = add(
        SCENE_MASTER,
        "generate",
        sources,
        reference_task_keys=sources,
        output_role="scene_master",
        output_box=full,
        params={
            "candidates": 4,
            "reserved_zones": list(zones or []),
            "scene_slots": scene_slots_info,
            **(
                {"background_intent": getattr(bg_layer, "prompt_intent", None) or bg_layer.label}
                if bg_layer
                else {}
            ),
            **(mono_params or {}),
            **({"source_reference": True} if sources else {}),
        },
        prompt=GenerationPromptV1(
            prompt=scene_draft.prompt,
            prompt_version="pending-compile",
            art_direction_hash=canonical_hash(plan.art_direction.model_dump(mode="json")),
        ),
        budget_units=1,
        qa=scene_draft.qa_expectations,
    )
    scene_task.prompt = compile(scene_task, scene_draft, plan.art_direction)

    add(
        BACKGROUND_CLEAN,
        "generate",
        [SCENE_MASTER],
        reference_task_keys=[SCENE_MASTER],
        layer_id=bg_layer.id if bg_layer else None,
        output_role="background_clean",
        output_box=full,
        params={"edit_mode": True, "candidates": 1, "background_clean_of": SCENE_MASTER},
        prompt=GenerationPromptV1(
            prompt=BACKGROUND_CLEAN_PROMPT,
            prompt_version="background-clean.v1",
            art_direction_hash=canonical_hash({"background": "clean"}),
        ),
        budget_units=1,
    )

    def separate_edit(
        key: str,
        image: str,
        element: str,
        *,
        layer_id: str | None = None,
        option_key: str | None = None,
    ) -> str:
        add(
            key,
            "generate",
            [image],
            reference_task_keys=[image],
            layer_id=layer_id,
            option_key=option_key,
            output_role="separated",
            output_box=full,
            params={
                "edit_mode": True,
                "candidates": 1,
                "character_separate_of": image,
                "key_hex": key_hex,
                "retry_suffix": SEPARATE_RETRY.format(element=element, key=key_name),
            },
            prompt=GenerationPromptV1(
                prompt=SEPARATE_PROMPT.format(element=element, key=key_name)[:3800],
                prompt_version="character-separate.v1",
                art_direction_hash=canonical_hash({"character": "separate", "key": key_hex}),
            ),
            budget_units=1,
        )
        return key

    def lift(
        key: str,
        separated: str,
        image: str,
        *,
        layer_id: str,
        option_key: str | None,
        role: str,
        register_to: str | None = None,
        crop_to_content: bool = False,
        crop_to_task: str | None = None,
        shadow: bool = False,
        extra_params: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        parents = [separated, image]
        if register_to and register_to not in parents:
            parents.append(register_to)
        if crop_to_task and crop_to_task not in parents:
            parents.append(crop_to_task)
        params: dict[str, Any] = {
            "key_hex": key_hex,
            "shadow": shadow,
            "regenerate_task_key": separated,
            **({"register_to": register_to} if register_to else {}),
            **({"crop_to_content": True} if crop_to_content else {}),
            **({"crop_to_task": crop_to_task} if crop_to_task else {}),
            **(extra_params or {}),
        }
        add(
            key,
            "separate_layer",
            parents,
            layer_id=layer_id,
            option_key=option_key,
            output_role=role,
            output_box=full,
            max_attempts=SEPARATE_ATTEMPTS,
            params=params,
            **kwargs,
        )

    def recolors(
        g: str,
        layer: LayerSpecV1,
        colors: list[Any],
        style_assets: dict[str, str],
        first: str,
        frame_box: Box,
    ) -> None:
        for color in colors:
            assert color.color_hex is not None
            source = next((k for k in style_assets if color.key.startswith(k + "-")), first)
            key = gkey(g, layer.id + "-" + color.key)
            add(
                key,
                "recolor",
                [style_assets[source]],
                layer_id=layer.id,
                option_key=color.key,
                output_role="asset",
                output_box=frame_box,
                params={"color_hex": color.color_hex, "recolor_mode": "lab"},
            )
            assets.append(key)

    for g, members in groups.items():
        s_t = slot_for_type(slots, g)
        default_in_slot = s_t.default or (s_t.options[0].key if s_t.options else "")
        pos = slot_position_label(slots, s_t)
        if default_in_slot == g:
            tm = SCENE_MASTER
        else:
            tm = f"{g}-type-master"
            add(
                tm,
                "generate",
                [SCENE_MASTER],
                reference_task_keys=[SCENE_MASTER],
                option_key=g,
                output_role="type_master",
                output_box=full,
                params={
                    "edit_mode": True,
                    "candidates": 1,
                    "type_master_of": SCENE_MASTER,
                    "slot_id": s_t.id,
                    "member_type": g,
                },
                prompt=GenerationPromptV1(
                    prompt=TYPE_MASTER_PROMPT.format(
                        position=pos, target=_member_description(g, members)
                    )[:3800],
                    prompt_version="type-master.v1",
                    art_direction_hash=canonical_hash({"type_master": g, "slot": s_t.id}),
                ),
                budget_units=1,
            )

        is_person = any(layer.role == "base_character" for layer in members)
        if is_person:
            base = next(layer for layer in members if layer.role == "base_character")
            frame_box = base.box or full
            parts = [layer for layer in members if layer.role.startswith("part_")]
            removals: list[str] = []
            garment_added = False
            for part_layer in parts:
                kind = part_layer.role.removeprefix("part_")
                if is_region(part_layer) or kind in {"eyes", "eye", "skin"}:
                    # Eyes and skin stay: a person without eyes reads as disturbing and gets refused.
                    continue
                if kind == "hair":
                    removals.append("hair -> bald smooth head, no hairline or fringe")
                elif kind in {"beard", "facial_hair"}:
                    removals.append(f"{kind} -> clean shaven")
                elif kind in {"glasses", "hat", "accessory"}:
                    removals.append(f"{kind} -> none")
                elif is_garment(kind):
                    if not garment_added:
                        removals.append(
                            f"{kind} -> simple plain neutral one-colour everyday clothes"
                        )
                        garment_added = True
                else:
                    removals.append(f"{kind} -> none")
            parts_desc = "; ".join(removals) if removals else "hair -> bald smooth head"
            mannequin = f"{g}-type-mannequin"
            add(
                mannequin,
                "generate",
                [tm],
                reference_task_keys=[tm],
                option_key=g,
                output_role="type_mannequin",
                output_box=full,
                params={
                    "edit_mode": True,
                    "candidates": 1,
                    "type_mannequin_of": tm,
                    "member_type": g,
                },
                prompt=GenerationPromptV1(
                    prompt=TYPE_MANNEQUIN_PROMPT.format(
                        member=base.label.lower(), position=pos, parts=parts_desc
                    )[:3800],
                    prompt_version="type-mannequin.v1",
                    art_direction_hash=canonical_hash({"type_mannequin": g, "parts": parts_desc}),
                ),
                budget_units=1,
            )
            base_sep = separate_edit(
                gkey(g, "base-character-separate"),
                mannequin,
                f"only the {base.label.lower()} in the {pos} position (whole character, full body)",
                layer_id=base.id,
            )
            base_norm = gkey(g, "base-character-normalize")
            lift(
                base_norm,
                base_sep,
                mannequin,
                layer_id=base.id,
                option_key=None,
                role="asset",
                crop_to_content=True,
                shadow=True,
                extra_params={"scene_slot": s_t.id},
            )
            assets.append(base_norm)
            for layer in parts:
                kind = layer.role.removeprefix("part_")
                lifted = is_region(layer)
                if lifted:
                    first, rest = layer.options[0], layer.options[1:]
                    styles = [first]
                    colors = [o for o in rest if o.color_hex][:MAX_COLORS]
                else:
                    styles = [o for o in layer.options if o.derivation in {"master", "generate"}][
                        : style_cap(kind)
                    ]
                    colors = [
                        o for o in layer.options if o.derivation == "recolor" and o.color_hex
                    ][:MAX_COLORS]
                if not styles:
                    continue
                style_assets: dict[str, str] = {}
                for style in styles:
                    normalized = gkey(g, layer.id + "-" + style.key)
                    if lifted:
                        region = separate_edit(
                            gkey(g, layer.id + "-region-separate"),
                            mannequin,
                            f"{base.label.lower()} in the {pos} position: {region_element(layer)}",
                            layer_id=layer.id,
                            option_key=style.key,
                        )
                        lift(
                            normalized,
                            region,
                            mannequin,
                            layer_id=layer.id,
                            option_key=style.key,
                            role="asset",
                            crop_to_task=base_norm,
                        )
                    elif is_none_option(style):
                        parent = normalized + "-empty"
                        add(
                            parent,
                            "region_layer",
                            [base_norm],
                            layer_id=layer.id,
                            option_key=style.key,
                            output_role="region_layer",
                            params={"empty": True},
                        )
                        add(
                            normalized,
                            "normalize",
                            [parent],
                            layer_id=layer.id,
                            option_key=style.key,
                            output_role="asset",
                            output_box=frame_box,
                            params={"fit": "contain", "keep_parent_size": True},
                        )
                    else:
                        if style.derivation == "master":
                            source_img = tm
                            review: dict[str, Any] = {}
                        else:
                            master = gkey(g, f"{layer.id}-{style.key}-master")
                            part_draft = drafts[master]
                            part_task = add(
                                master,
                                "generate",
                                [tm],
                                reference_task_keys=[tm],
                                layer_id=layer.id,
                                option_key=style.key,
                                output_role="master",
                                output_box=full,
                                params={"edit_part": True, "part_kind": kind, "in_scene": True},
                                prompt=GenerationPromptV1(
                                    prompt=part_draft.prompt,
                                    prompt_version="pending-compile",
                                    art_direction_hash=canonical_hash(
                                        plan.art_direction.model_dump(mode="json")
                                    ),
                                ),
                                budget_units=1,
                            )
                            part_task.prompt = compile(part_task, part_draft, plan.art_direction)
                            source_img = master
                        separated = separate_edit(
                            normalized + "-separate",
                            source_img,
                            f"{base.label.lower()} in the {pos} position: {layer.label.lower()} ({style.label})",
                            layer_id=layer.id,
                            option_key=style.key,
                        )
                        parent = normalized + "-layer"
                        lift(
                            parent,
                            separated,
                            source_img,
                            layer_id=layer.id,
                            option_key=style.key,
                            role="overlay",
                            register_to=tm,
                            crop_to_task=base_norm,
                        )
                        if style.derivation != "master":
                            review = {
                                "max_attempts": 3,
                                "params": {
                                    "fit": "contain",
                                    "keep_parent_size": True,
                                    "part_review_of": parent,
                                    "part_kind": kind,
                                    "layer_label": layer.label,
                                    "option_intent": style.prompt_intent or style.label,
                                    "regenerate_task_key": source_img,
                                    "regenerate_also": [separated, parent],
                                    "part_review_base": base_norm,
                                },
                            }
                        else:
                            review = {"params": {"fit": "contain", "keep_parent_size": True}}
                        add(
                            normalized,
                            "normalize",
                            [parent],
                            layer_id=layer.id,
                            option_key=style.key,
                            output_role="asset",
                            output_box=frame_box,
                            **review,
                        )
                    style_assets[style.key] = normalized
                    assets.append(normalized)
                recolors(g, layer, colors, style_assets, styles[0].key, frame_box)
        else:
            for layer in (item for item in members if item.role.startswith("part_")):
                frame_box = layer.box or full
                style_assets = {}
                styles = _drawn_styles(layer)
                first_asset: str | None = None
                for idx, style in enumerate(styles):
                    if idx == 0 or style.derivation == "master":
                        source_img = tm
                    else:
                        master = pet_master(g, layer, style.key)
                        pet_draft = drafts[master]
                        pet_task = add(
                            master,
                            "generate",
                            [tm],
                            reference_task_keys=[tm],
                            layer_id=layer.id,
                            option_key=style.key,
                            output_role="master",
                            output_box=full,
                            params={"edit_part": True, "part_kind": "body", "in_scene": True},
                            prompt=GenerationPromptV1(
                                prompt=pet_draft.prompt,
                                prompt_version="pending-compile",
                                art_direction_hash=canonical_hash(
                                    plan.art_direction.model_dump(mode="json")
                                ),
                            ),
                            budget_units=1,
                        )
                        pet_task.prompt = compile(pet_task, pet_draft, plan.art_direction)
                        source_img = master
                    separated = separate_edit(
                        gkey(g, f"{layer.id}-{style.key}-separate"),
                        source_img,
                        f"only the {layer.label.lower()} ({style.label}) in the {pos} position",
                        layer_id=layer.id,
                        option_key=style.key,
                    )
                    key = gkey(g, f"{layer.id}-{style.key}")
                    if idx == 0:
                        lift(
                            key,
                            separated,
                            source_img,
                            layer_id=layer.id,
                            option_key=style.key,
                            role="asset",
                            crop_to_content=True,
                            shadow=True,
                            extra_params={"scene_slot": s_t.id},
                        )
                        first_asset = key
                    else:
                        lift(
                            key,
                            separated,
                            source_img,
                            layer_id=layer.id,
                            option_key=style.key,
                            role="asset",
                            register_to=tm,
                            crop_to_task=first_asset,
                            shadow=True,
                        )
                    style_assets[style.key] = key
                    assets.append(key)
                if styles:
                    colors = [o for o in layer.options if o.derivation == "recolor" and o.color_hex]
                    recolors(g, layer, colors[:MAX_COLORS], style_assets, styles[0].key, frame_box)
    return tasks, assets
