"""Structural review of a layer plan draft against the source product structure.

The findings go back to Gemini as a repair request, so Gemini fixes its own plan.
Only objective structure is checked (unmapped source fields, layers hiding each other,
missing subject or base layers); taste (option counts, colour vs shape) is left to Gemini.
Rules read only the source field structure and the plan's own layer roles. Messages carry
our rule text, source field keys and option keys only, never model prose.
"""

from app.artwork.contracts import DraftLayerV1, LayerPlanDraftV1, NormBox
from app.creative.context import IMAGE_FIELD_TYPES, TEXT_FIELD_TYPES, SourceFieldV1

# Bump when the review rules change, so cached plans are re-planned.
VERSION = "plan-review.v18"


def covers_canvas(layer: DraftLayerV1) -> bool:
    box = layer.box
    return layer.framing.value == "canvas" or box is None or (box.w >= 0.95 and box.h >= 0.95)


def hides_others(layer: DraftLayerV1) -> bool:
    """A full-canvas drawn layer that is neither an overlay, a background nor a stacked part."""
    role = layer.role.casefold()
    return (
        layer.type.value in {"image", "choice"}
        and covers_canvas(layer)
        and "overlay" not in role
        and "background" not in role
        and role != "base_character"
        and role not in {"subject_choice", "member_slot"}
        and not role.startswith("part_")
    )


def _overlap_share(a: NormBox, b: NormBox) -> float:
    """Intersection area as a share of the smaller box (units cancel out)."""
    w = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    h = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min(a.w * a.h, b.w * b.h)
    return (w * h) / smaller if smaller > 0 else 0.0


def shared_spot_choices(draft: LayerPlanDraftV1) -> list[str]:
    """Choice layers drawn in (mostly) the same spot: their options would sit on each other."""
    choices = [
        layer
        for layer in draft.layers
        if layer.type.value == "choice"
        and layer.box is not None
        and "overlay" not in layer.role.casefold()
        and "background" not in layer.role.casefold()
        and layer.role not in {"base_character", "member_slot"}
        and not layer.role.startswith("part_")
    ]
    clashing: list[str] = []
    for i, a in enumerate(choices):
        for b in choices[i + 1 :]:
            # A swapped subject is cut out and placed on its scene by design.
            if {a.role, b.role} & {"subject_choice"} and (covers_canvas(a) or covers_canvas(b)):
                continue
            if a.box and b.box and _overlap_share(a.box, b.box) >= 0.5:
                clashing += [x for x in (a.id, b.id) if x not in clashing]
    return clashing


def unmapped_fields(
    draft: LayerPlanDraftV1, idea_fields: list[str], fields: list[SourceFieldV1] | None = None
) -> list[str]:
    """Idea personalization fields no layer renders and the plan did not call a variant.

    A layer rendering one of a field's folded branch lists (a breed list under a pet
    picker) renders that field.
    """
    covered = {layer.source_field for layer in draft.layers if layer.source_field}
    # A member type's fields are rendered by its own layers as a whole (a part layer holds
    # both a shape field and its colour field), once that type has layers.
    planned = {layer.group for layer in draft.layers if layer.group}
    for member in draft.member_types:
        if member.key in planned:
            covered |= set(member.source_fields)
    # Letters the buyer types are always rendered, never a choice of physical item.
    typed = {field.key for field in fields or [] if field.type in TEXT_FIELD_TYPES}
    covered |= set(draft.product_variant_fields) - typed
    for field in fields or []:
        if covered & set(field.nested_keys):
            covered.add(field.key)
    return [key for key in idea_fields if key not in covered]


# Source field types the buyer actually fills or picks ("unknown" ones are hidden helpers).
BUYER_FIELD_TYPES = IMAGE_FIELD_TYPES | {"radio", "text", "textarea"}


# A swapped subject is the focal point: its box covers at least this share of the canvas.
MIN_SUBJECT_AREA = 0.15


def _subject_issues(draft: LayerPlanDraftV1, modules: list[str]) -> list[str]:
    """A swappable subject: its own layer, large, clear of text, not a character build."""
    if "subject_choice" not in modules:
        return []
    issues: list[str] = []
    subjects = [layer for layer in draft.layers if layer.role == "subject_choice"]
    if not subjects:
        return [
            "subject_missing: the buyer swaps the whole subject (a breed, an animal, a "
            "vehicle); draw the scene with the default subject in place and add one choice "
            "layer with role subject_choice listing the kinds, each option one whole subject"
        ]
    if any(layer.role == "base_character" for layer in draft.layers) and (
        "character_parts" not in modules
    ):
        issues.append(
            "subject_as_character: a swapped subject is not a character with parts; remove "
            "base_character and draw the scene as the whole-canvas art layer"
        )
    if len(subjects) > 1:
        issues.append(
            "subject_single: one swapped subject per design; merge the subject_choice "
            "layers into one whose options are every kind"
        )
    if not any(
        layer.type.value in {"image", "choice"}
        and layer.role not in {"subject_choice", "frame_overlay", "base_character"}
        and not layer.role.startswith("part_")
        and covers_canvas(layer)
        for layer in draft.layers
    ):
        issues.append(
            "subject_scene_missing: the subject is drawn in its scene; add the whole-canvas "
            "art layer (the scene) under the subject_choice layer"
        )
    texts = [layer.box for layer in draft.layers if layer.type.value == "text" and layer.box]
    for layer in subjects:
        # The subject is drawn in its scene and cut out by comparison: a box is only a hint.
        box = layer.box
        if box is not None and not covers_canvas(layer):
            if box.w * box.h < MIN_SUBJECT_AREA:
                issues.append(
                    f"subject_too_small: {layer.id} is the focal point; make its box at least "
                    "a quarter of the canvas area, where the example puts the subject"
                )
            if any(_overlap_share(box, text) >= 0.2 for text in texts):
                issues.append(
                    f"subject_under_text: text boxes overlap {layer.id}; keep the text clear "
                    "of the subject"
                )
        if sum(o.derivation == "master" for o in layer.options) != 1:
            issues.append(f"subject_master: {layer.id} needs exactly one master option")
    return issues


# Source field types that pick among words, not pictures.
WORD_FIELD_TYPES = {"radio", "select"}


def _phrase_choices(draft: LayerPlanDraftV1, fields: list[SourceFieldV1]) -> list[str]:
    """A choice of words drawn as images: Muse letters it badly (or not at all)."""
    by_key = {f.key: f for f in fields}
    flagged = []
    for layer in draft.layers:
        if layer.type.value != "choice" or layer.role in {"subject_choice", "member_slot"}:
            continue
        field = by_key.get(layer.source_field or "")
        picks_words = field is not None and field.type in WORD_FIELD_TYPES and not field.nested_keys
        box = layer.box
        strip = box is not None and box.h > 0 and box.w / box.h >= 4
        words = [len(o.label.split()) for o in layer.options if not o.color_hex]
        every = len(words) == len(layer.options) >= 2
        # Sentences (quotes) on a word field, or short phrases laid out as a strip.
        sentences = picks_words and every and min(words) >= 3
        if sentences or (strip and every and min(words) >= 2):
            flagged.append(layer.id)
    if not flagged:
        return []
    return [
        f"phrase_choice_drawn: {', '.join(flagged[:4])} lets the buyer pick words or phrases; "
        "make it a text layer (type text) with presets listing the phrases (our own wording, "
        "the first the default) and max_length for the longest, not a drawn choice layer"
    ]


def group_issues(draft: LayerPlanDraftV1, modules: list[str] | None = None) -> list[str]:
    """Member types (groups): each owns its base and parts; slots pick among the groups."""
    layers = draft.layers
    slots = [layer for layer in layers if layer.role == "member_slot"]
    members = [layer for layer in layers if layer.group and layer.type.value != "text"]
    issues: list[str] = []
    if not slots and not members:
        if modules and "member_groups" in modules:
            issues.append(
                "member_groups_missing: the buyer picks each member's type; give every type a "
                "group (a base_character plus its part_<kind> layers, or for an animal one "
                "part_body choice of whole animals), all with group, and add member_slot layers"
            )
        return issues
    groups = sorted({layer.group for layer in members if layer.group})
    for group in groups:
        mine = [layer for layer in members if layer.group == group]
        bases = [layer for layer in mine if layer.role == "base_character"]
        parts = [
            layer for layer in mine if layer.role.startswith("part_") and layer.role != "part_body"
        ]
        bodies = [layer for layer in mine if layer.role == "part_body"]
        if len(bases) > 1:
            issues.append(
                f"group_base_count: group {group} has {len(bases)} base_character layers; "
                "each person type has exactly one"
            )
        if parts and not bases:
            issues.append(
                f"part_without_base: group {group} has part_* layers but no base_character "
                "layer; add exactly one image layer with role base_character and that group"
            )
        if not bases and not bodies:
            issues.append(
                f"group_empty: group {group} has no base_character and no part_body choice; "
                "a person type needs a base_character, an animal type one part_body choice"
            )
        if bases and bodies:
            issues.append(
                f"group_mixed: group {group} has both a base_character and a part_body; split "
                "person and animal types into separate groups"
            )
        counts: dict[str, int] = {}
        for layer in mine:
            if layer.role.startswith("part_"):
                counts[layer.role] = counts.get(layer.role, 0) + 1
        repeated = sorted(role for role, count in counts.items() if count > 1)
        if repeated:
            issues.append(
                f"parts_not_per_person: group {group} has several {', '.join(repeated)} layers; "
                "a group is one member, so it has one layer per part kind"
            )
    stray = [
        layer.id
        for layer in layers
        if layer.role.startswith("part_") or layer.role == "base_character"
        if not layer.group
    ]
    if stray:
        issues.append(
            f"part_group_missing: layers {', '.join(stray[:6])} need a group (the member type "
            "they belong to) because the design has member types"
        )
    if not slots:
        issues.append(
            "member_slots_missing: add member_slot choice layers (a box each, options = the "
            "group keys) so the buyer places each member"
        )
    slot_ids = {layer.id for layer in slots}
    for slot in slots:
        unknown = sorted(o.key for o in slot.options if o.key not in groups)
        if unknown:
            issues.append(
                f"slot_option_unknown: {slot.id} offers {', '.join(unknown[:6])}, which are "
                "not groups of any layer; its option keys must be group keys"
            )
        if slot.box is None:
            issues.append(f"slot_box_missing: {slot.id} needs a box (where the member stands)")
    named = [
        layer.id
        for layer in layers
        if layer.type.value == "text" and layer.group and layer.group not in slot_ids
    ]
    if named:
        issues.append(
            f"name_group_unknown: text layers {', '.join(named[:6])} have a group that is not "
            "a member_slot layer id; a name layer's group is the slot it names"
        )
    return issues


def required_fields(fields: list[SourceFieldV1], idea_fields: list[str] | None) -> list[str]:
    """The real product's buyer-facing fields; the idea's fields when the source has none."""
    keys = [field.key for field in fields if field.type in BUYER_FIELD_TYPES]
    return list(dict.fromkeys(keys)) if keys else list(idea_fields or [])


def review_draft(
    draft: LayerPlanDraftV1,
    fields: list[SourceFieldV1],
    modules: list[str] | None = None,
    max_subjects: int = 1,
    idea_fields: list[str] | None = None,
) -> list[str]:
    issues: list[str] = []
    missing = unmapped_fields(draft, required_fields(fields, idea_fields), fields)
    if missing:
        issues.append(
            f"field_unmapped: personalization fields {', '.join(missing)} are rendered by "
            "no layer; every field the buyer fills or picks needs a layer whose source_field is "
            "that key (letters or digits become a text layer, other options a choice layer); "
            "only a field that chooses the physical item itself (material, base colour, size, "
            "model) goes in product_variant_fields instead"
        )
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
    grouped = any(layer.role == "member_slot" or layer.group for layer in draft.layers)
    issues += group_issues(draft, modules)
    if modules and "character_parts" in modules and not parts:
        issues.append(
            "stacked_parts_missing: the profile says options swap parts of one drawn subject; "
            "use one base_character image layer and a part_<kind> choice layer per part field"
        )
    if parts and not grouped and draft.characters_in_base > 1:
        # Each person needs their own part layers: one shared hair layer leaves the
        # others bald (the base is drawn bald and in a fitted underlayer).
        counts: dict[str, int] = {}
        for layer in parts:
            counts[layer.role] = counts.get(layer.role, 0) + 1
        short = sorted(
            role
            for role, count in counts.items()
            if count < draft.characters_in_base
            and role.removeprefix("part_") not in {"skin", "eyes", "glasses", "accessory"}
        )
        if short:
            issues.append(
                f"parts_not_per_person: the base draws {draft.characters_in_base} people but "
                f"{', '.join(short)} has fewer layers than people; give every person their own "
                "part layer per drawn part (e.g. hair_person_1, hair_person_2), labelled by "
                "position (Left person hair ...), each option's prompt_intent naming that "
                "person by position and changing only them"
            )
    if parts and not grouped and not any(layer.role == "base_character" for layer in draft.layers):
        issues.append(
            "part_without_base: part_* layers are drawn onto one character; add exactly one "
            "image layer with role base_character (the fixed character) below them"
        )
    issues += _subject_issues(draft, modules or [])
    issues += _phrase_choices(draft, fields)
    covering = [layer.id for layer in draft.layers if hides_others(layer)]
    if len(covering) >= 2:
        issues.append(
            f"layers_hide_each_other: layers {', '.join(covering[:6])} each cover the whole "
            "canvas and are not transparent overlays, so the top one hides the others; choices "
            "that are alternatives of the same spot must be ONE design_choice layer with all "
            "alternatives as options, and stacked layers must be transparent overlays with "
            "their own box"
        )
    backgrounds = [
        layer
        for layer in draft.layers
        if layer.type.value in {"image", "choice"}
        and covers_canvas(layer)
        and "background" in layer.role.casefold()
    ]
    # Draft layers are listed bottom to top.
    position = {id(layer): index for index, layer in enumerate(draft.layers)}
    hidden = [
        bg.id
        for bg in backgrounds
        if any(hides_others(top) and position[id(top)] > position[id(bg)] for top in draft.layers)
    ]
    if hidden:
        issues.append(
            f"background_hidden: layer {', '.join(hidden[:4])} is drawn under a layer that "
            "covers the whole canvas with a complete design, so the buyer never sees it and "
            "its look (shape, base, hanging tab) is lost; when an option redraws the whole "
            "design, make that ONE choice layer the only drawn design (its master is the "
            "default look, the others its alternatives) and drop the hidden layer"
        )
    shared = shared_spot_choices(draft)
    if shared:
        issues.append(
            f"choices_share_spot: choice layers {', '.join(shared[:6])} are drawn in the same "
            "spot, so their options would sit on top of each other; if the buyer picks one of "
            "them (for example an icon OR an initial), merge them into ONE design_choice layer "
            "whose options include every alternative; otherwise give each layer its own "
            "separate box"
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
    return issues
