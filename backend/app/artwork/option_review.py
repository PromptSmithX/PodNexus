"""Gemini checks the planned options for near-verbatim copies of the example product.

Only the flagged options are replaced: Gemini writes a new name and concept for each, and
code patches exactly those options into the current plan. Code never writes option text.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.ai.base import AIProviderError
from app.artwork.contracts import (
    LayerPlanDraftV1,
    OptionReplacementV1,
    OptionReviewV1,
    to_key,
)
from app.artwork.prompts.option_review_v1 import VERSION as OPTION_REVIEW_VERSION

logger = structlog.get_logger()
__all__ = [
    "OPTION_REVIEW_VERSION",
    "OptionOutcome",
    "apply_replacements",
    "option_payload",
    "review_options",
    "revise_payload",
]

ReviewCall = Callable[[dict[str, Any]], Awaitable[OptionReviewV1]]
ReviseCall = Callable[
    [LayerPlanDraftV1, list[dict[str, str]], list[str]], Awaitable[LayerPlanDraftV1]
]


@dataclass
class OptionOutcome:
    draft: LayerPlanDraftV1
    rounds: int = 0
    flagged: list[dict[str, str]] = field(default_factory=list)
    unresolved: list[dict[str, str]] = field(default_factory=list)
    revised: int = 0

    def diagnostics(self) -> dict[str, Any]:
        return {
            "rounds": self.rounds,
            "revised": self.revised,
            "flagged": self.flagged,
            "unresolved": self.unresolved,
            "notes": [
                f"option_review_unresolved:{u['layer_key']}:{u['option_key']}"
                for u in self.unresolved
            ],
        }


def _error_fields(error: Exception) -> dict[str, Any]:
    return {
        "reason": type(error).__name__,
        "code": getattr(error, "code", None),
        "diagnostics": list(getattr(error, "diagnostics", []) or [])[:8],
    }


# A fixed image layer has no options: its own concept is reviewed under this option key.
DESIGN_KEY = "_design"


def _entries(layer: Any) -> list[dict[str, str]]:
    if layer.options:
        return [
            {"option_key": o.key, "name": o.label, "concept": o.prompt_intent}
            for o in layer.options
        ]
    return [{"option_key": DESIGN_KEY, "name": layer.id, "concept": layer.prompt_intent}]


def option_payload(draft: LayerPlanDraftV1) -> dict[str, Any]:
    """The choice and image layers with each option's key, name and concept.

    An image layer without options is listed with one entry, its own design, so the main
    artwork is checked for originality as strictly as the options.
    """
    return {
        "layers": [
            {
                "layer_key": layer.id,
                "type": layer.type.value,
                "role": layer.role,
                "concept": layer.prompt_intent,
                "options": _entries(layer),
            }
            for layer in draft.layers
            if layer.type.value in {"choice", "image"}
        ]
    }


def _failed(result: OptionReviewV1, draft: LayerPlanDraftV1) -> list[dict[str, str]]:
    known = {
        (layer.id, entry["option_key"])
        for layer in draft.layers
        if layer.type.value in {"choice", "image"}
        for entry in _entries(layer)
    }
    return [
        {
            "layer_key": item.layer_key,
            "option_key": item.option_key,
            "evidence": item.evidence,
            "issue": item.issue,
        }
        for item in result.options
        if not item.passed and (item.layer_key, item.option_key) in known
    ]


def revise_payload(
    draft: LayerPlanDraftV1, failed: list[dict[str, str]], example_patterns: list[str]
) -> dict[str, Any]:
    """What Gemini needs to rename only the flagged options: they, their siblings, the style."""
    flagged_layers = {item["layer_key"] for item in failed}
    return {
        "flagged": failed,
        "example_patterns": example_patterns,
        "art_direction": draft.art_direction.model_dump(mode="json"),
        "layers": [
            {
                "layer_key": layer.id,
                "role": layer.role,
                "concept": layer.prompt_intent,
                "options": _entries(layer),
            }
            for layer in draft.layers
            if layer.id in flagged_layers
        ],
    }


def apply_replacements(
    draft: LayerPlanDraftV1, failed: list[dict[str, str]], replacements: list[OptionReplacementV1]
) -> LayerPlanDraftV1:
    """Patch Gemini's new name and concept into exactly the flagged options of the draft.

    Everything else (layers, boxes, derivations, colours, order) stays as it was. An option
    keeps its old key when the new one is empty or already taken in its layer.
    """
    flagged = {(item["layer_key"], item["option_key"]) for item in failed}
    wanted = {
        (r.layer_key, r.option_key): r
        for r in replacements
        if (r.layer_key, r.option_key) in flagged
    }
    if not wanted:
        return draft
    data = draft.model_dump(mode="json")
    for layer in data["layers"]:
        if (layer["id"], DESIGN_KEY) in wanted and not layer["options"]:
            layer["prompt_intent"] = wanted[(layer["id"], DESIGN_KEY)].prompt_intent[:600]
        taken = {o["key"] for o in layer["options"]}
        for option in layer["options"]:
            new = wanted.get((layer["id"], option["key"]))
            if new is None:
                continue
            key = to_key(new.new_key) if new.new_key.strip() else option["key"]
            if key != option["key"] and key in taken:
                key = option["key"]
            taken = (taken - {option["key"]}) | {key}
            if layer.get("default") == option["key"]:
                layer["default"] = key
            option["key"] = key
            option["label"] = (new.label.strip() or option["label"])[:40]
            option["prompt_intent"] = new.prompt_intent.strip()[:600] or option["prompt_intent"]
    return LayerPlanDraftV1.model_validate(data)


async def review_options(
    *, draft: LayerPlanDraftV1, rounds: int, review: ReviewCall, revise: ReviseCall
) -> OptionOutcome:
    """Review, then let Gemini rename the failed options; at most `rounds` revisions.

    Whatever is still flagged afterwards is reported, never blocking; the latest valid
    plan is kept.
    """
    outcome = OptionOutcome(draft)
    if rounds <= 0:
        return outcome
    for attempt in range(rounds + 1):
        try:
            result = await review(option_payload(outcome.draft))
        except (AIProviderError, ValueError) as error:
            logger.warning("option_review_failed", **_error_fields(error), attempt=attempt)
            return outcome
        flagged = _failed(result, outcome.draft)
        outcome.rounds = attempt + 1
        outcome.unresolved = flagged
        logger.info("option_review_round", attempt=attempt + 1, flagged=flagged)
        if not flagged or attempt == rounds:
            break
        outcome.flagged.extend(flagged)
        try:
            outcome.draft = await revise(outcome.draft, flagged, list(result.example_patterns))
        except (AIProviderError, ValueError) as error:
            logger.warning("option_revision_failed", **_error_fields(error))
            break
        outcome.revised += 1
    for item in outcome.unresolved:
        logger.warning(
            "option_review_unresolved", layer=item["layer_key"], option=item["option_key"]
        )
    return outcome
