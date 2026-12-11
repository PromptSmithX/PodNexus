"""General quality review of a layer plan draft against the source product structure.

The findings go back to Gemini as a repair request, so Gemini fixes its own plan.
Nothing here is tied to one product: rules read only the source field structure
(option counts, shape vs colour fields) and the plan's own layer roles. Messages carry
our rule text, source field keys and option keys only, never model prose.
"""

from app.artwork.character_graph import COLOUR_WORDS as CHARACTER_COLOUR_WORDS
from app.artwork.contracts import DraftLayerV1, LayerPlanDraftV1
from app.creative.context import IMAGE_FIELD_TYPES, SourceFieldV1

# Bump when the review rules change, so cached plans are re-planned.
VERSION = "plan-review.v6"
MIN_SHAPES = 8
MAX_SHAPES = 12
# Generic colour words; an option named only after a colour is a colour, not a shape.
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
    "light",
    "dark",
    "medium",
    "ivory",
    "olive",
    "bronze",
    "espresso",
}
ALL_COLOUR_WORDS = COLOUR_WORDS | CHARACTER_COLOUR_WORDS
COLOUR_FIELD_HINTS = ("color", "colour", "skin", "tone", "shade")


def is_colour_field(field: SourceFieldV1) -> bool:
    key = field.key.casefold()
    if key.endswith("_style"):
        return False
    return key.endswith("_variant") or any(hint in key for hint in COLOUR_FIELD_HINTS)


def is_colour_key(key: str) -> bool:
    words = [w for w in key.casefold().replace("_", "-").split("-") if w]
    return bool(words) and all(w in ALL_COLOUR_WORDS or w.isdigit() for w in words)


def drawn(layer: DraftLayerV1) -> list[str]:
    """Drawn shapes only: options that carry a colour or a colour name are colours."""
    return [
        o.key
        for o in layer.options
        if o.derivation in {"master", "generate"} and not o.color_hex and not is_colour_key(o.key)
    ]


def review_draft(
    draft: LayerPlanDraftV1,
    fields: list[SourceFieldV1],
    modules: list[str] | None = None,
    max_subjects: int = 1,
) -> list[str]:
    issues: list[str] = []
    photos = [layer for layer in draft.layers if layer.type.value == "photo"]
    if (
        modules
        and "design_choice" in modules
        and not any(layer.role == "design_choice" for layer in draft.layers)
    ):
        issues.append(
            "design_choice_missing: a source option switches the whole design; give that "
            "choice layer role design_choice with clearly different complete designs"
        )
    if not any(layer.type.value in {"image", "choice"} for layer in draft.layers):
        issues.append(
            "no_original_artwork: every design needs at least one generated original artwork "
            "layer (e.g. a drawn body, frame, outfit or scene around the photo/text slots)"
        )
    boxes = [layer.box for layer in photos if layer.box is not None]
    if any(
        a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h
        for i, a in enumerate(boxes)
        for b in boxes[i + 1 :]
    ):
        issues.append(
            "photo_slots_overlap: photo layer boxes must not overlap; give each photo its "
            "own separate area with a small gap"
        )
    if modules and "customer_photo" in modules and "multi_subject" in modules:
        if len(photos) < max_subjects:
            issues.append(
                f"photo_slots_missing: buyers may upload up to {max_subjects} photos; plan "
                f"{max_subjects} photo layers (person_1 ...) in a layout balanced for each count"
            )
    parts = [layer for layer in draft.layers if layer.role.startswith("part_")]
    if modules and "character_parts" in modules and not parts:
        issues.append(
            "stacked_parts_missing: the profile says options swap parts of one drawn subject; "
            "use one base_character image layer and a part_<kind> choice layer per part field"
        )
    if parts and not any(layer.role == "base_character" for layer in draft.layers):
        issues.append(
            "part_without_base: part_* layers are drawn onto one character; add exactly one "
            "image layer with role base_character (the fixed character) below them"
        )
    shape_counts = sorted(
        (len(drawn(layer)) for layer in draft.layers if layer.type.value == "choice"),
        reverse=True,
    )
    for field in fields:
        if field.type not in IMAGE_FIELD_TYPES or is_colour_field(field):
            continue
        wanted = min(field.option_count, MIN_SHAPES)
        if field.option_count >= 3 and not any(count >= wanted for count in shape_counts):
            issues.append(
                f"shape_field_underused: source field {field.key} offers {field.option_count} "
                f"different shapes; its layer needs {wanted} to {MAX_SHAPES} clearly different "
                "drawn options (one master, the rest generate); colours of it stay recolor"
            )
    for layer in draft.layers:
        glyphs = [o for o in layer.options if len(o.label.strip()) == 1 and o.label.isalnum()]
        if (
            layer.type.value == "choice"
            and len(glyphs) >= 3
            and len(glyphs) * 2 > len(layer.options)
        ):
            issues.append(
                f"glyphs_drawn: layer {layer.id} options are single letters/digits; make it a "
                "text layer (max_length 1-3, an approved font), styled by the design, never "
                "one generated image per letter"
            )
            continue
        generated = [o.key for o in layer.options if o.derivation == "generate"]
        colour_named = [
            o.key
            for o in layer.options
            if o.derivation == "generate" and (o.color_hex or is_colour_key(o.key))
        ]
        if layer.role == "part_skin" and generated:
            issues.append(
                f"region_colour_drawn: layer {layer.id} changes only colour; use one master "
                "and recolor options with color_hex, no generate"
            )
        elif len(colour_named) >= 2:
            issues.append(
                f"colours_drawn: layer {layer.id} options {', '.join(colour_named[:6])} are "
                "colours; keep one drawn shape per style and make colours recolor with "
                "color_hex (combo keys <style>-<colour>)"
            )
    return issues
