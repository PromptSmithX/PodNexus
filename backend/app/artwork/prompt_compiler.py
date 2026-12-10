"""Compile prose only. Muse runtime controls never come from model output."""

import hashlib
import json
from collections.abc import Iterable

from app.artwork.contracts import ArtDirectionV1, GenerationPromptV1, TaskPromptDraftV1, TaskSpecV1
from app.artwork.prompts.art_direction_v1 import PREFIX, VERSION
from app.artwork.sanitize import clean_text, source_denylist

PROMPT_VERSION = "task_prompts.v1+" + VERSION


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
    direction = f"Style: {art_direction.style}. Palette: {', '.join(art_direction.palette)}. Lighting: {art_direction.lighting}. Motifs: {', '.join(art_direction.motifs)}."
    constraints = "No text, no letters, no numbers, no watermark, no people photos, no product mockup. Keep reserved photo and text zones calm, empty and high contrast."
    if isinstance(task, TaskSpecV1):
        if task.output_box:
            constraints += f" Front-facing composition with width-to-height aspect {task.output_box.w}:{task.output_box.h}."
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
    # The frozen GenerationPromptV1 contract is stricter than the helper's 4000 limit.
    if len(prompt) > 1800:
        raise ValueError("compiled_prompt_too_long")
    return GenerationPromptV1(
        prompt=prompt,
        negative_constraints=draft.negative_constraints,
        prompt_version=PROMPT_VERSION,
        art_direction_hash=canonical_hash(art_direction.model_dump(mode="json")),
    )
