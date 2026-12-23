"""Gemini reviews the exact Muse prompts and repairs its own text; code never rewrites it."""

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import structlog

from app.ai.base import AIProviderError
from app.artwork.character_graph import base_group, draft_key
from app.artwork.contracts import (
    ArtworkPlanV1,
    PromptReviewV1,
    PromptSetDraftV1,
    TaskPromptDraftV1,
    TaskReviewV1,
    TaskSpecV1,
)
from app.artwork.prompts.prompt_review_v1 import VERSION as PROMPT_REVIEW_VERSION
from app.artwork.task_graph import compile_task_graph

logger = structlog.get_logger()
__all__ = ["PROMPT_REVIEW_VERSION", "ReviewOutcome", "review_prompt_set"]

ReviewCall = Callable[[dict[str, Any]], Awaitable[PromptReviewV1]]
RegenerateCall = Callable[[dict[str, list[str]], dict[str, Any]], Awaitable[PromptSetDraftV1]]

# Objective checks only: copied text, contradictions, part-edit scope. Taste (wording,
# style, concreteness) and anti-copy (option review) are handled elsewhere.
CRITERIA = ("no_copied_text", "no_contradiction", "part_edit_scope")


GENERIC_OPTION_WORDS = frozenset(
    {"none", "default", "plain", "natural", "standard", "other", "normal", "basic", "simple"}
)


def base_contradictions(plan: Any, base_draft: TaskPromptDraftV1 | None) -> list[str]:
    """Deterministic check: the neutral base must not name an option it will be edited into."""
    layers = getattr(plan, "layers", None)
    if base_draft is None or not layers:
        return []
    text = base_draft.prompt
    hits: list[str] = []
    for layer in layers:
        if not str(getattr(layer, "role", "")).startswith("part_"):
            continue
        for option in getattr(layer, "options", []):
            name = str(option.label).strip()
            if len(name) < 4 or name.lower() in GENERIC_OPTION_WORDS:
                continue
            if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE):
                hits.append(f"'{name}' ({layer.label})")
    if not hits:
        return []
    return [
        "Criterion no_contradiction failed; evidence: the base prompt names option(s) "
        + ", ".join(hits)
        + " that part edits add later. The base must show those parts plain and neutral "
        "and never mention any option's name, pattern or colour."
    ]


def _error_fields(error: Exception) -> dict[str, Any]:
    return {
        "reason": type(error).__name__,
        "code": getattr(error, "code", None),
        "diagnostics": list(getattr(error, "diagnostics", []) or [])[:8],
    }


def _problems(item: TaskReviewV1) -> list[str]:
    """Failed or missing criteria with their evidence, plus the reviewer's issues.

    The verdict comes only from the checks; a stated ok is ignored.
    """
    problems = [
        f"Criterion {check.criterion} failed; evidence: {check.evidence}"
        for check in item.failed_checks
    ]
    problems += [
        f"Criterion {name} was not checked; check it with quoted evidence."
        for name in CRITERIA
        if name not in {check.criterion for check in item.checks}
    ]
    if problems:
        problems += item.issues
    return problems


@dataclass
class ReviewOutcome:
    prompts: PromptSetDraftV1
    rounds: int = 0
    flagged: dict[str, list[str]] = field(default_factory=dict)
    unresolved: dict[str, list[str]] = field(default_factory=dict)

    def diagnostics(self) -> dict[str, Any]:
        return {
            "rounds": self.rounds,
            "flagged": self.flagged,
            "unresolved": self.unresolved,
            "notes": [f"prompt_review_unresolved:{key}" for key in self.unresolved],
        }


def _role(task: TaskSpecV1) -> str:
    params = task.params
    refs = task.reference_task_keys
    if params.get("edit_part"):
        return (
            f"part edit of base image {refs[0] if refs else 'unknown'}: changes only the "
            f"{params.get('part_kind', 'specified part')} and keeps everything else"
        )
    if isinstance(params.get("base_notes"), list):
        return (
            "base master that later part edits modify (each part an option changes must "
            f"be plain and neutral); fixed technical notes: {params['base_notes']}"
        )
    if task.option_key and refs and not str(refs[0]).startswith("source-ref"):
        return f"option '{task.option_key}': an edit of the master image {refs[0]}"
    if task.option_key:
        return f"option '{task.option_key}': an alternative design drawn on its own"
    if params.get("overlay"):
        return "overlay layer on plain white (background removed later)"
    if params.get("photo_guide"):
        return "main artwork drawn around grey customer-photo slots from the layout guide"
    return "standalone layer master"


def _describe_reference(key: str, tasks: dict[str, TaskSpecV1]) -> str:
    if key.startswith("source-ref"):
        return "example product photo"
    task = tasks.get(key)
    if task is None:
        return "earlier task output"
    if task.operation.value == "photo_guide":
        return "layout guide with flat grey photo slots"
    return f"image produced by task {key} ({task.output_role or task.operation.value})"


def build_payload(
    tasks: dict[str, TaskSpecV1],
    drafts: dict[str, TaskPromptDraftV1],
    keys: Sequence[str],
) -> dict[str, Any]:
    items = []
    for key in keys:
        # The base draft is compiled under the draft task when a bald base follows it.
        is_base, group = base_group(key)
        task = tasks.get(key) or (tasks.get(draft_key(group)) if is_base else None)
        if task is None or task.prompt is None:
            continue
        items.append(
            {
                "task_key": key,
                "role": _role(task),
                "reference_task_keys": task.reference_task_keys,
                "references": {
                    ref: _describe_reference(ref, tasks) for ref in task.reference_task_keys
                },
                "gemini_draft": drafts[key].prompt,
                "negative_constraints": drafts[key].negative_constraints,
                "compiled_prompt": task.prompt.prompt,
            }
        )
    return {"task_keys": [item["task_key"] for item in items], "tasks": items}


async def review_prompt_set(
    *,
    plan: ArtworkPlanV1,
    prompts: PromptSetDraftV1,
    keys: Sequence[str],
    source_image_ids: Sequence[UUID | str],
    rounds: int,
    review: ReviewCall,
    regenerate: RegenerateCall,
) -> ReviewOutcome:
    """Review, then let Gemini rewrite flagged prompts; at most `rounds` repair attempts.

    Every repair is re-reviewed. Whatever remains flagged afterwards is reported, never
    blocking, and Gemini's latest text is kept untouched.
    """
    outcome = ReviewOutcome(prompts)
    if rounds <= 0:
        return outcome
    current = {draft.task_key: draft for draft in prompts.prompts}
    for attempt in range(rounds + 1):
        graph = compile_task_graph(
            plan, PromptSetDraftV1(prompts=list(current.values())), source_image_ids
        )
        payload = build_payload({t.task_key: t for t in graph.tasks}, current, keys)
        flagged: dict[str, list[str]] = {}
        try:
            result = await review(payload)
        except (AIProviderError, ValueError) as error:
            logger.warning("prompt_review_failed", **_error_fields(error), attempt=attempt)
            return outcome
        reviewed = set(payload["task_keys"])
        for item in result.reviews:
            if item.task_key in reviewed:
                problems = _problems(item)
                if problems:
                    flagged[item.task_key] = problems
        for key in reviewed:
            is_base, group = base_group(key)
            if not is_base:
                continue
            members = [
                layer
                for layer in getattr(plan, "layers", None) or []
                if not group or getattr(layer, "group", None) == group
            ]
            precheck = base_contradictions(SimpleNamespace(layers=members), current.get(key))
            if precheck:
                flagged.setdefault(key, [])[:0] = precheck
        for key in reviewed - {item.task_key for item in result.reviews}:
            flagged[key] = ["Not reviewed: every criterion must be checked with evidence."]
        outcome.rounds = attempt + 1
        outcome.unresolved = flagged
        logger.info("prompt_review_round", attempt=attempt + 1, flagged=flagged)
        if not flagged or attempt == rounds:
            break
        for key, issues in flagged.items():
            outcome.flagged.setdefault(key, []).extend(issues)
        previous = {key: current[key] for key in flagged}
        try:
            repaired = await regenerate(
                flagged,
                {
                    key: {
                        "prompt": draft.prompt,
                        "negative_constraints": draft.negative_constraints,
                    }
                    for key, draft in previous.items()
                },
            )
        except (AIProviderError, ValueError) as error:
            logger.warning("prompt_repair_failed", **_error_fields(error))
            break
        for draft in repaired.prompts:
            if draft.task_key in flagged:
                current[draft.task_key] = draft
        outcome.prompts = PromptSetDraftV1(prompts=[current[k] for k in keys if k in current])
    if outcome.unresolved:
        logger.warning("prompt_review_unresolved", unresolved=outcome.unresolved)
    return outcome
