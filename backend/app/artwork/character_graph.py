"""Character branch of the existing DAG; all edits reference the owned base only."""

import re
from typing import Any

import structlog

from app.artwork.contracts import (
    ArtworkPlanV1,
    Box,
    ChoiceOptionV1,
    GenerationPromptV1,
    LayerSpecV1,
    TaskPromptDraftV1,
    TaskSpecV1,
)
from app.artwork.prompt_compiler import canonical_hash, compile

# Bump when graph/layer logic changes so cached plans are not reused.
VERSION = "character-graph.v16"
BASE = "base-character-master"
# The drawn character first; BASE is then the same character with the hair removed, so
# every hairstyle sits on a clean head (no old fringe showing under the new hair).
DRAFT = "base-character-draft"
BALD = (
    "Remove all of the character's hair completely: a smooth, clean, bald head with the "
    "same skin tone, no hairline, no stubble, no fringe."
)
# Parts that are not garments; every other part kind (top, bottom, shorts, underwear,
# dress, apron ...) is a garment: probed by its own label and covered by the new option.
NON_GARMENT = {"hair", "skin", "eyes", "glasses", "accessory"}


def is_garment(kind: str) -> bool:
    return kind not in NON_GARMENT


def region_probe(part: str) -> str:
    """Generic probe: the part is named by the plan, never by a hard-coded body description."""
    return (
        f"Paint the whole {part.lower()} region exactly as drawn in the base solid flat pure "
        "green (#00FF00), keeping its exact shape; keep everything else unchanged."
    )


# Kept as an alias: every part (garment or not) is probed the same way.
garment_probe = region_probe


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
ZONE_MARGIN = {"hair": 0.2, "top": 0.15, "bottom": 0.15, "glasses": 0.1}
# Parts whose options are colours of an existing base region: probe the region once,
# lift it as a layer and recolor it (no generated edits, so they always line up).
REGION_KINDS = {"skin", "eyes"}
COLOUR_WORDS = {
    "black",
    "white",
    "gray",
    "grey",
    "silver",
    "red",
    "pink",
    "orange",
    "yellow",
    "gold",
    "golden",
    "green",
    "blue",
    "navy",
    "purple",
    "violet",
    "brown",
    "beige",
    "tan",
    "cream",
    "blond",
    "blonde",
    "platinum",
    "auburn",
    "ginger",
    "copper",
    "chestnut",
    "hazel",
    "amber",
    "honey",
    "caramel",
    "chocolate",
    "ash",
    "strawberry",
    "raven",
    "jet",
    "mocha",
    "ivory",
    "olive",
    "bronze",
    "espresso",
    "fair",
    "light",
    "dark",
    "medium",
    "deep",
    "warm",
    "cool",
    "pale",
    "rich",
    "teal",
    "turquoise",
    "emerald",
    "sapphire",
}


def colour_named(option: ChoiceOptionV1) -> bool:
    """A colour choice: it has a colour, or its name is only colour words."""
    if option.color_hex:
        return True
    words = [w for w in str(option.key).lower().replace("_", "-").split("-") if w]
    return bool(words) and all(w in COLOUR_WORDS or w.isdigit() for w in words)


def is_region(layer: LayerSpecV1) -> bool:
    """Skin is always colours of one region; eyes only when their options are colours
    (eye shapes or expressions are drawn edits like any other part)."""
    kind = layer.role.removeprefix("part_")
    if kind == "skin":
        return True
    others = [o for o in layer.options[1:] if not is_none_option(o)]
    return kind == "eyes" and all(o.derivation == "recolor" or colour_named(o) for o in others)


DEFAULT_COLORS = {
    "skin": ["#ffdbc6", "#f1c27d", "#d19a66", "#a0662f", "#704020", "#4a2c1a"],
    "eyes": ["#6b4423", "#2e6db4", "#3f8f4a", "#8e7a3a", "#5d6a73", "#2b1d14"],
}
NONE_WORDS = {"none", "no", "without", "nothing", "no-glasses", "no-accessory", "0"}


def is_none_option(option: Any) -> bool:
    """A "none" choice (e.g. no glasses) is an empty layer, never a Muse edit."""
    key = str(option.key).lower()
    label = str(option.label).strip().lower()
    return key in NONE_WORDS or label in NONE_WORDS or label.startswith("no ")


# Our own generic hairstyle libraries, picked by the idea's recipient; used only when the
# plan offers too few hair shapes (colours alone are not a real choice).
HAIRSTYLES = {
    "feminine": [
        ("long-wavy", "Long Wavy", "long wavy hair falling past the shoulders"),
        ("bob-bangs", "Bob With Bangs", "a chin-length bob with straight bangs"),
        ("high-bun", "High Bun", "hair pulled up into a neat high top bun"),
        ("space-buns", "Space Buns", "two round space buns on top of the head"),
        ("curly", "Curly", "big voluminous curly hair"),
        ("side-braid", "Side Braid", "a long side braid over one shoulder"),
        ("pixie", "Pixie Cut", "a short tousled pixie cut with a side-swept fringe"),
        ("ponytail", "Ponytail", "a long high ponytail"),
        ("low-bun", "Low Bun", "a neat low bun with soft face-framing strands"),
        ("half-up", "Half Up", "long straight hair with a small half-up top knot"),
    ],
    "masculine": [
        ("short-crop", "Short Crop", "a short neat crop"),
        ("side-part", "Side Part", "a classic short side part"),
        ("buzz", "Buzz Cut", "a very short buzz cut"),
        ("quiff", "Quiff", "a short quiff swept up at the front"),
        ("curly-top", "Curly Top", "short sides with curly hair on top"),
        ("messy", "Messy", "short messy textured hair"),
        ("slick-back", "Slicked Back", "hair slicked back neatly"),
        ("medium-wavy", "Medium Wavy", "medium-length wavy hair to the ears"),
        ("man-bun", "Man Bun", "longer hair tied in a small bun at the back"),
        ("receding", "Receding", "short hair with a receding hairline"),
    ],
    "neutral": [
        ("short-tousled", "Short Tousled", "short tousled hair"),
        ("bob", "Bob", "a chin-length bob"),
        ("curly", "Curly", "big voluminous curly hair"),
        ("long-straight", "Long Straight", "long straight hair past the shoulders"),
        ("ponytail", "Ponytail", "a high ponytail"),
        ("buzz", "Buzz Cut", "a very short buzz cut"),
        ("side-part", "Side Part", "a short side part"),
        ("bun", "Top Bun", "hair pulled up into a top bun"),
        ("wavy", "Medium Wavy", "medium-length wavy hair"),
        ("braids", "Two Braids", "two braids over the shoulders"),
    ],
}
FEMININE = {
    "woman",
    "women",
    "her",
    "she",
    "mom",
    "mother",
    "mum",
    "grandma",
    "grandmother",
    "wife",
    "girl",
    "girls",
    "daughter",
    "sister",
    "aunt",
    "niece",
    "bride",
    "lady",
    "ladies",
    "nana",
    "girlfriend",
}
MASCULINE = {
    "man",
    "men",
    "him",
    "he",
    "dad",
    "father",
    "grandpa",
    "grandfather",
    "husband",
    "boy",
    "boys",
    "son",
    "brother",
    "uncle",
    "nephew",
    "groom",
    "gentleman",
    "papa",
    "boyfriend",
    "guy",
    "guys",
}


def audience_kind(audience: str) -> str:
    words = set(re.findall(r"[a-z]+", audience.casefold()))
    feminine, masculine = len(words & FEMININE), len(words & MASCULINE)
    if feminine > masculine:
        return "feminine"
    if masculine > feminine:
        return "masculine"
    return "neutral"


MIN_HAIR_STYLES = 4


# Hair colour words, so a plan that lists colours as separate drawings is still read
# as colours (a CPU recolor each), never as hairstyles.
HAIR_COLOURS = {
    "blond": "#e6c27a",
    "blonde": "#e6c27a",
    "golden": "#d4a542",
    "platinum": "#e5e4e2",
    "brown": "#6b4423",
    "light-brown": "#a67b5b",
    "dark-brown": "#3b2416",
    "chestnut": "#7b3f1d",
    "auburn": "#8d3b23",
    "ginger": "#c0622d",
    "red": "#b5442a",
    "copper": "#b06030",
    "black": "#1c1c1c",
    "gray": "#9e9e9e",
    "grey": "#9e9e9e",
    "silver": "#c0c0c0",
    "white": "#eeeeee",
    "pink": "#e88bb0",
    "blue": "#3f6fc4",
    "purple": "#7b4fa0",
    "green": "#4f8f4f",
}


def _hair_colour(option: ChoiceOptionV1) -> str | None:
    if option.color_hex:
        return option.color_hex
    for text in (str(option.key).lower(), str(option.label).lower().replace(" ", "-")):
        if text in HAIR_COLOURS:
            return HAIR_COLOURS[text]
    return None


def ensure_hair_styles(layer: LayerSpecV1, audience: str = "") -> LayerSpecV1:
    """Give a hair layer real hairstyles x colours when the plan only offers colours."""
    if layer.role != "part_hair":
        return layer
    shapes = [o for o in layer.options if o.derivation == "generate" and _hair_colour(o) is None]
    if len(shapes) + 1 >= MIN_HAIR_STYLES:
        return layer
    colours = [
        (o.key, o.label, _hair_colour(o)) for o in layer.options if _hair_colour(o) is not None
    ]
    first = colours[0][1].lower() if colours else "light brown"
    options: list[ChoiceOptionV1] = []
    library = HAIRSTYLES[audience_kind(audience)]
    for index, (key, label, description) in enumerate(library):
        options.append(
            ChoiceOptionV1(
                key=key,
                label=label,
                derivation="master" if index == 0 else "generate",
                prompt_intent=f"give the character {description}, {first} hair colour",
            )
        )
        for ckey, clabel, chex in colours[1:]:
            options.append(
                ChoiceOptionV1(
                    key=f"{key}-{ckey}"[:48],
                    label=f"{label} {clabel}"[:40],
                    derivation="recolor",
                    color_hex=chex,
                )
            )
    return layer.model_copy(update={"options": options, "default": library[0][0]})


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


def arrange_layers(layers: list[LayerSpecV1], audience: str = "") -> list[LayerSpecV1]:
    bases = [layer for layer in layers if layer.role == "base_character"]
    if not bases:
        return layers
    if len(bases) != 1:
        raise ValueError("character_requires_one_base")
    base = bases[0]
    arranged = [trim_part_options(ensure_hair_styles(layer, audience)) for layer in layers]
    for before, after in zip(layers, arranged, strict=True):
        if before is not after:
            # Last-resort safety net: Gemini's repaired plan still had too few hairstyles.
            structlog.get_logger().warning(
                "character_fallback_hair_library", layer=after.id, kind=audience_kind(audience)
            )
    layers = arranged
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


def generation_keys(plan: ArtworkPlanV1) -> list[str]:
    keys = [BASE]
    for layer in plan.layers:
        if layer.role.startswith("part_") and layer.role != "part_skin":
            if is_region(layer):
                continue
            styles = [o for o in layer.options if o.derivation in {"master", "generate"}]
            kind = layer.role.removeprefix("part_")
            for o in [o for o in styles if not is_none_option(o)][: style_cap(kind)]:
                keys.append(
                    layer.id + "-master"
                    if o.derivation == "master"
                    else f"{layer.id}-{o.key}-master"
                )
    return keys


def build(
    plan: ArtworkPlanV1,
    drafts: dict[str, TaskPromptDraftV1],
    source_refs: list[str] | None = None,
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
        refs: list[str] | None = None,
        notes: list[str] | None = None,
        candidates: int = 1,
        sources: list[str] | None = None,
    ) -> None:
        refs = refs if refs is not None else ([BASE] if part else [])
        sources = sources or []
        task = add(
            key,
            "generate",
            [*refs, *sources],
            reference_task_keys=[*refs, *sources],
            layer_id=layer_id,
            option_key=option_key,
            output_role=role,
            output_box=box,
            params={"edit_part": bool(part), "part_kind": part}
            | ({"probe_of": refs[0]} if refs and refs != [BASE] else {})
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

    notes = base_notes([layer for layer in plan.layers if layer.role.startswith("part_")])
    base_draft = drafts[BASE]
    if any(layer.role == "part_hair" for layer in plan.layers):
        generate(
            DRAFT,
            base_draft.model_copy(update={"task_key": DRAFT}),
            layer_id=base.id,
            role="draft",
            notes=notes,
            candidates=BASE_CANDIDATES,
            sources=source_refs,
        )
        generate(
            BASE,
            TaskPromptDraftV1(task_key=BASE, prompt=BALD),
            layer_id=base.id,
            part="hair",
            refs=[DRAFT],
        )
    else:
        # No hair option: the drawn base is final (no bald step).
        generate(
            BASE,
            base_draft,
            layer_id=base.id,
            notes=notes,
            candidates=BASE_CANDIDATES,
            sources=source_refs,
        )
    # The bald base has no hair to probe: an empty hair region keeps the CPU steps uniform.
    add("hair-region", "region_layer", [BASE], params={"empty": True}, output_role="hair_region")
    part_layers = [layer for layer in plan.layers if layer.role.startswith("part_")]
    kinds = {layer.role.removeprefix("part_") for layer in part_layers}
    kinds -= {
        layer.role.removeprefix("part_")
        for layer in part_layers
        if layer.role == "part_eyes" and not is_region(layer)
    }
    # The cutout always needs the skin/body region, even when it is not a customer choice.
    probes = {"skin": region_probe("skin")}
    for layer in part_layers:
        kind = layer.role.removeprefix("part_")
        if kind != "hair":
            probes[kind] = region_probe(layer.label)
    for region, prompt in probes.items():
        if region == "hair" or (region != "skin" and region not in kinds):
            continue
        probe = "probe-" + region
        generate(probe, TaskPromptDraftV1(task_key=probe, prompt=prompt), part=region, role=probe)
        add(region + "-region", "region_mask", [BASE, probe], output_role=region + "_region")
    cutout = "base-character-cutout"
    add(
        cutout,
        "base_cutout",
        [BASE, "hair-region", "skin-region"],
        layer_id=base.id,
        output_role="cutout",
    )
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
        # The planner's box is a hint: widen it generously so a part is never clipped
        # (hair may fall to the shoulders, a top covers the arms).
        margin = ZONE_MARGIN.get(kind, 0.15)
        x0, y0 = max(0.0, x0 - margin), max(0.0, y0 - margin)
        x1, y1 = min(1.0, x1 + margin), min(1.0, y1 + margin)
        if kind == "hair":
            x0, y0, x1, y1 = min(x0, 0.05), 0.0, max(x1, 0.95), max(y1, 0.7)
        zone = {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}
        # Lenient caps: keep the first options instead of rejecting the whole plan.
        lifted = is_region(layer)
        if lifted:
            # One lifted region; every other option is a colour of it (default palette
            # when the planner gave no colour).
            first, rest = layer.options[0], layer.options[1:]
            palette = DEFAULT_COLORS[kind]
            styles = [first]
            colors = [
                o
                if o.color_hex
                else o.model_copy(update={"color_hex": palette[(i + 1) % len(palette)]})
                for i, o in enumerate(rest[:MAX_COLORS])
            ]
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
            normalized = layer.id + "-" + style.key
            if lifted:
                parent = layer.id + "-region-layer"
                add(
                    parent,
                    "region_layer",
                    [BASE, kind + "-region"],
                    layer_id=layer.id,
                    option_key=style.key,
                    output_role="region_layer",
                )
            elif is_none_option(style):
                parent = normalized + "-empty"
                add(
                    parent,
                    "region_layer",
                    [BASE],
                    layer_id=layer.id,
                    option_key=style.key,
                    output_role="region_layer",
                    params={"empty": True},
                )
            else:
                master = (
                    layer.id + "-master" if style.derivation == "master" else normalized + "-master"
                )
                # Gemini's (reviewed, possibly repaired) draft is the edit text; the plan
                # option concept is only its input, never substituted afterwards.
                draft = drafts[master]
                generate(master, draft, layer_id=layer.id, option_key=style.key, part=kind)
                masks: list[str] = []
                extra: dict[str, Any] = {}
                if kind == "hair":
                    # Muse paints this edit's own hair green: an exact hair mask instead of
                    # guessing from colour differences (light hair on pale skin).
                    probe = normalized + "-probe"
                    generate(
                        probe,
                        TaskPromptDraftV1(task_key=probe, prompt=region_probe("hair")),
                        layer_id=layer.id,
                        option_key=style.key,
                        part="hair",
                        role="probe-hair-style",
                        refs=[master],
                    )
                    add(
                        normalized + "-mask",
                        "region_mask",
                        [BASE, probe],
                        layer_id=layer.id,
                        option_key=style.key,
                        output_role="hair_style_region",
                    )
                    masks = [normalized + "-mask"]
                    extra = {"part_mask": "new", "regenerate_also": [probe, normalized + "-mask"]}
                elif is_garment(kind):
                    masks = [kind + "-region"]
                    extra = {"part_mask": "old"}
                parent = normalized + "-extract"
                add(
                    parent,
                    "extract_overlay",
                    [BASE, master, "hair-region", "skin-region", *masks],
                    layer_id=layer.id,
                    option_key=style.key,
                    output_role="overlay",
                    max_attempts=2,
                    params={
                        "part_kind": kind,
                        "zone_box_normalized": zone,
                        "regenerate_task_key": master,
                        **extra,
                    },
                )
            review: dict[str, Any] = {}
            if parent.endswith("-extract"):
                # Gemini judges the cut option on the base; a defect redraws the option.
                followers = [parent]
                if kind == "hair":
                    followers = [normalized + "-probe", normalized + "-mask", parent]
                review = {
                    "max_attempts": 3,
                    "params": {
                        "part_review_of": parent,
                        "part_kind": kind,
                        "layer_label": layer.label,
                        "option_intent": style.prompt_intent or style.label,
                        "regenerate_task_key": master,
                        "regenerate_also": followers,
                    },
                }
            add(
                normalized,
                "normalize",
                [parent],
                layer_id=layer.id,
                option_key=style.key,
                output_role="asset",
                output_box=box,
                **review,
            )
            style_assets[style.key] = normalized
            assets.append(normalized)
        for color in colors:
            assert color.color_hex is not None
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
                params={"color_hex": color.color_hex, "recolor_mode": "lab"},
            )
            assets.append(key)
    return tasks, assets
