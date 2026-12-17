"""Gemini checks the planned options for originality; Gemini revises its own plan.

Code only collects the failed options and hands them back; it never rewrites option text.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.ai.base import AIProviderError
from app.artwork.contracts import LayerPlanDraftV1, OptionReviewV1
from app.artwork.prompts.option_review_v1 import VERSION as OPTION_REVIEW_VERSION

logger = structlog.get_logger()
__all__ = ["OPTION_REVIEW_VERSION", "OptionOutcome", "option_payload", "review_options"]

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


async def review_options(
    *, draft: LayerPlanDraftV1, rounds: int, review: ReviewCall, revise: ReviseCall
) -> OptionOutcome:
    """Review, then let Gemini replace failed options; at most `rounds` revisions.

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
