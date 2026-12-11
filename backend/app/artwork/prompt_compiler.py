"""Compile prose only. Muse runtime controls never come from model output."""

import hashlib
import json
from collections.abc import Iterable

from app.artwork.contracts import ArtDirectionV1, GenerationPromptV1, TaskPromptDraftV1, TaskSpecV1
from app.artwork.prompts.art_direction_v1 import PREFIX, VERSION
from app.artwork.sanitize import clean_text, source_denylist

PROMPT_VERSION = "task_prompts.v1+flat+" + VERSION
KEEP = (
    "Use the reference image as the exact base: same character, same face, same pose, "
    "same camera framing, same size and position in the frame, same objects, "
    "same art style and colors. Change ONLY the {part}; every other pixel stays identical. "
    "Plain flat pure white background. No text."
)


def canonical_hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode()
    ).hexdigest()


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
        prompt = (
            KEEP.format(part=str(task.params.get("part_kind", "specified part")))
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
                "One single subject only, front-facing, the whole subject described above fully "
                "inside the frame and centered with margin, "
                + "".join(f"{note}, " for note in base_notes)
                + "plain flat pure white background, no shadow on the background, no text, "
                "no letters, no watermark, not a product photo or mockup.",
            ]
        )
        return GenerationPromptV1(
            prompt=prompt[:3800],
            negative_constraints=draft.negative_constraints,
            prompt_version=PROMPT_VERSION + "+character-base.v1",
            art_direction_hash=canonical_hash(art_direction.model_dump(mode="json")),
        )
    direction = f"Style: {art_direction.style}. Palette: {', '.join(art_direction.palette)}. Lighting: {art_direction.lighting}. Motifs: {', '.join(art_direction.motifs)}."
    constraints = "Flat print artwork only: not a photo of a product, garment, model, table or scene around the design. No text, no letters, no numbers, no watermark, no people photos, no product mockup. Keep reserved photo and text zones calm, empty and high contrast."
    if isinstance(task, TaskSpecV1):
        if task.output_box:
            constraints += f" Front-facing composition with width-to-height aspect {task.output_box.w}:{task.output_box.h}."
        if task.params.get("photo_guide"):
            constraints += " The reference image is only a layout guide: each flat grey shape marks where a customer's photo is placed later. Keep every grey shape at exactly the same place and size as one empty flat grey area, and draw the artwork around it so it reads naturally as that photo's spot (for example the head or face of a drawn body, or a framed window). Replace the white with the artwork."
        if task.params.get("overlay"):
            constraints += " Use a plain flat #FFFFFF background for subsequent background removal."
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
    prompt = " ".join([PREFIX, direction, draft.prompt, *draft.negative_constraints, constraints])
    # GenerationPromptV1 allows 3800 chars (Muse helper limit is 4000).
    if len(prompt) > 3800:
        raise ValueError("compiled_prompt_too_long")
    return GenerationPromptV1(
        prompt=prompt,
        negative_constraints=draft.negative_constraints,
        prompt_version=PROMPT_VERSION,
        art_direction_hash=canonical_hash(art_direction.model_dump(mode="json")),
    )
