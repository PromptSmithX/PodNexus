"""Compile prose only. Muse runtime controls never come from model output."""

import hashlib
import json
from collections.abc import Iterable

from app.artwork.contracts import ArtDirectionV1, GenerationPromptV1, TaskPromptDraftV1, TaskSpecV1
from app.artwork.prompts.art_direction_v1 import PREFIX, VERSION
from app.artwork.sanitize import clean_text, source_denylist

PROMPT_VERSION = "task_prompts.v10+" + VERSION
SINGLE_DESIGN = "Exactly one single design, not a set, sheet or grid of variations."
NO_COPIES = "No watermark, no copied text, logo or brand."
# One-colour production (engraving, embossing): replaces the colour and background parts of
# the general print-ready sentence.
MONO_CONSTRAINTS = (
    "Single colour solid black artwork on a plain pure white background, no other colours, "
    "no gradients or fine hatching, exactly as it appears on the print area; no surrounding "
    "product, mockup, table or real-world scene. " + NO_COPIES + " No text, letters or "
    "numbers unless the design described above includes them. " + SINGLE_DESIGN
)
# Print-ready artwork in the rendering style the description gives (no background colour
# is forced: the art may fill the print area edge to edge).
GENERAL_CONSTRAINTS = (
    "Print-ready artwork exactly as it appears on the print area, in the rendering style "
    "described above; no surrounding product, mockup or real-world scene. " + NO_COPIES
)
NO_OTHER_TEXT = " No text, letters or numbers unless the design described above includes them."
KEEP = (
    "Use the reference image as the exact base: same subject, pose, framing, size, objects, "
    "rendering style and colors. Change ONLY the {part}; every other pixel stays identical. "
    "Plain flat pure white background. No text unless the change below asks for it."
)
KEEP_IN_SCENE = (
    "Use the reference image as the exact base: same scene, background, subjects, pose, "
    "framing, size, objects, rendering style and colors. Change ONLY the {part}; every other "
    "pixel stays identical. No text unless the change below asks for it."
)


def canonical_hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode()
    ).hexdigest()


def _source_note(task: TaskSpecV1 | str) -> str:
    """Generic rule for example product images attached as references."""
    if not isinstance(task, TaskSpecV1) or not task.params.get("source_reference"):
        return ""
    order = (
        "The first reference image is the layout guide; the following reference images are "
        "example products. "
        if task.params.get("photo_guide")
        else "The reference images are example products. "
    )
    return (
        " "
        + order
        + "Match the printed artwork's rendering style and viewpoint; the design itself is new, "
        "as described. Ignore the real scene around the product (real models, backgrounds, "
        "lighting)."
    )


def compile(
    task: TaskSpecV1 | str,
    draft: TaskPromptDraftV1,
    art_direction: ArtDirectionV1,
    *,
    denylist: Iterable[str] = (),
) -> GenerationPromptV1:
    key = task.task_key if isinstance(task, TaskSpecV1) else task
    if draft.task_key != key:
        raise ValueError("prompt_task_mismatch")
    deny = set(denylist) | source_denylist(())
    parts = [
        art_direction.style,
        art_direction.lighting,
        *art_direction.motifs,
        draft.prompt,
        *draft.negative_constraints,
        *draft.qa_expectations,
    ]
    if any(not clean_text(part, deny) for part in parts if part):
        raise ValueError("unsafe_generation_prompt")
    if isinstance(task, TaskSpecV1) and task.params.get("edit_part"):
        template = KEEP_IN_SCENE if task.params.get("in_scene") else KEEP
        prompt = (
            template.format(part=str(task.params.get("part_kind", "specified part")))
            + " "
            + draft.prompt
        )
        if len(prompt) > 3800:
            raise ValueError("compiled_prompt_too_long")
        return GenerationPromptV1(
            prompt=prompt,
            negative_constraints=[],
            prompt_version=PROMPT_VERSION + "+character-edit.v1",
            art_direction_hash=canonical_hash(art_direction.model_dump(mode="json")),
        )
    notes = task.params.get("base_notes") if isinstance(task, TaskSpecV1) else None
    if isinstance(notes, list):
        base_notes = [str(note) for note in notes]
        # Every part is later drawn onto this image, so its framing must be fixed and clean.
        prompt = " ".join(
            [
                PREFIX,
                f"Style: {art_direction.style}. Palette: {', '.join(art_direction.palette)}.",
                draft.prompt,
                "Framed as described above with the whole visible subject centered, "
                + "".join(f"{note}, " for note in base_notes)
                + "ONLY the subject(s) on a completely empty plain pure white background, "
                "no wreath, border or frame, no shadow (it is cut out later). "
                + NO_COPIES
                + " No text unless described above."
                + _source_note(task),
            ]
        )
        return GenerationPromptV1(
            prompt=prompt[:3800],
            negative_constraints=draft.negative_constraints,
            prompt_version=PROMPT_VERSION + "+character-base.v1",
            art_direction_hash=canonical_hash(art_direction.model_dump(mode="json")),
        )
    # Shared style and palette keep the set coherent; the per-task prompt (written by Gemini
    # with the full art direction) carries its own subject, motifs and any lighting.
    mono = isinstance(task, TaskSpecV1) and task.params.get("print_method") == "mono_engraving"
    direction = f"Style: {art_direction.style}." + (
        "" if mono else f" Palette: {', '.join(art_direction.palette)}."
    )
    constraints = MONO_CONSTRAINTS if mono else GENERAL_CONSTRAINTS + NO_OTHER_TEXT
    lettering = task.params.get("design_text") if isinstance(task, TaskSpecV1) else None
    if isinstance(lettering, list) and lettering and not mono:
        # A designer's mock-up: the sample text is lettered into the art (erased later).
        samples = ", ".join(
            f"'{item.get('text')}' ({item.get('label')})"
            for item in lettering
            if isinstance(item, dict) and item.get("text")
        )
        constraints = (
            GENERAL_CONSTRAINTS
            + f" Letter exactly these sample texts into the artwork, each once, spelled "
            f"exactly: {samples}; place and style each as the description and the example "
            "products show (on the surface made to carry it, in professional outlined "
            "lettering following that surface's tilt or curve), large and fully legible, "
            "and no other text."
        )
    constraints += " " + SINGLE_DESIGN
    if isinstance(task, TaskSpecV1):
        if task.output_box:
            constraints += (
                f" Composition with width-to-height aspect {task.output_box.w}:{task.output_box.h}."
            )
        if task.params.get("photo_guide"):
            constraints += " The reference image is only a layout guide: each flat grey shape marks where a customer's photo is placed later. Keep every grey shape at exactly the same place and size as one empty flat grey area and draw the artwork around it so it reads naturally as that photo's spot (for example the face of a drawn body, or a framed window); the rest of the guide becomes the artwork."
        constraints += _source_note(task)
        if task.params.get("overlay"):
            constraints += " Use a plain flat #FFFFFF background for subsequent background removal."
        subject = task.params.get("subject_in_scene")
        if isinstance(subject, dict) and subject.get("intent"):
            # The swappable subject is drawn in its scene (measured and swapped later).
            constraints += (
                f" The scene shows {str(subject['intent']).rstrip('. ')}, large and clearly "
                "visible, resting naturally where the example products show it, in the same "
                "light as the scene, with its own natural cast shadow."
            )
        scene_slots = task.params.get("scene_slots")
        if isinstance(scene_slots, list) and scene_slots:
            bg_intent = str(task.params.get("background_intent") or "").strip()
            slot_parts = [
                f"on the {s.get('position', 'centre')}: {s.get('description', s.get('default_type', 'member'))}"
                for s in scene_slots
                if isinstance(s, dict)
            ]
            bg_note = f" Background: {bg_intent.rstrip('. ')}." if bg_intent else ""
            constraints += (
                f"{bg_note} Draw the complete scene with every member standing full body from "
                "head to feet in their place, matching the scene lighting and style: "
                + "; ".join(slot_parts)
                + ". Do NOT draw any text, names, letters or numbers; leave clean space where text boxes are."
            )
        zones = task.params.get("reserved_zones")
        if isinstance(zones, list):
            for zone in zones:
                if not isinstance(zone, dict):
                    continue
                x, y, w, h = (zone.get(key) for key in ("x", "y", "w", "h"))
                if not all(isinstance(number, (int, float)) for number in (x, y, w, h)):
                    raise ValueError("invalid_reserved_zone")
                assert isinstance(x, (int, float)) and isinstance(y, (int, float))
                assert isinstance(w, (int, float)) and isinstance(h, (int, float))
                horizontal = (
                    "left" if x + w / 2 < 0.33 else "right" if x + w / 2 > 0.67 else "central"
                )
                vertical = (
                    "upper" if y + h / 2 < 0.33 else "lower" if y + h / 2 > 0.67 else "middle"
                )
                kind = "photo" if zone.get("kind") == "photo" else "text"
                constraints += f" Keep the {vertical} {horizontal} {kind} area calm and empty."
    # negative_constraints are appended as an "Avoid:" line at submission, never as content.
    prompt = " ".join([PREFIX, direction, draft.prompt, constraints])
    # GenerationPromptV1 allows 3800 chars (Muse helper limit is 4000).
    if len(prompt) > 3800:
        raise ValueError("compiled_prompt_too_long")
    return GenerationPromptV1(
        prompt=prompt,
        negative_constraints=draft.negative_constraints,
        prompt_version=PROMPT_VERSION,
        art_direction_hash=canonical_hash(art_direction.model_dump(mode="json")),
    )
