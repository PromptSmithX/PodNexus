import json
from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from pydantic import BaseModel, ValidationError

from app.ai.base import AIProviderError

logger = structlog.get_logger()

# Display strings a buyer or reviewer reads: an over-long one is trimmed, never fatal.
DISPLAY_FIELDS = frozenset({"label", "name", "title", "description", "note", "reason"})


def _trim(text: str, limit: int) -> str:
    """Cut at a word boundary within the limit (a hard cut when there is no space)."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    return (cut[:space] if space > 0 else cut).rstrip(" ,;:-")


def _trim_display_strings(raw: str, exc: ValidationError) -> str | None:
    """The raw JSON with every over-long display string trimmed, or None when any error is
    something else (or cannot be located), so other failures stay failures."""
    errors = exc.errors()
    if not errors or any(
        e["type"] != "string_too_long" or not e["loc"] or e["loc"][-1] not in DISPLAY_FIELDS
        for e in errors
    ):
        return None
    try:
        data: Any = json.loads(raw)
    except ValueError:
        return None
    for e in errors:
        limit = (e.get("ctx") or {}).get("max_length")
        if not isinstance(limit, int):
            return None
        node = data
        for part in e["loc"][:-1]:
            try:
                node = node[part]
            except (KeyError, IndexError, TypeError):
                return None
        key = e["loc"][-1]
        if not isinstance(node, dict) or not isinstance(node.get(key), str):
            return None
        node[key] = _trim(node[key], limit)
    return json.dumps(data, ensure_ascii=False)


async def validate_structured[T: BaseModel](
    raw: str,
    model: type[T],
    *,
    repair: Callable[[str, list[str]], Awaitable[str]] | None = None,
) -> T:
    """Validate once, optionally repair once; diagnostics contain no input values.

    When the answer (after the repair, or when none is allowed) fails only because display
    strings are too long, they are trimmed at a word boundary instead of failing.
    """
    for attempt in range(2):
        try:
            return model.model_validate_json(raw)
        except ValidationError as exc:
            # value_error messages are our own validator text (never input values): keep them
            # so the repair prompt and the UI say what rule was broken.
            diagnostics = [
                f"{'.'.join(str(p) for p in e['loc'])}:{e['type']}"
                + (
                    f":{e['msg'].removeprefix('Value error, ')[:120]}"
                    if e["type"] == "value_error"
                    else ""
                )
                for e in exc.errors()
            ]
            if attempt == 0 and repair is not None:
                raw = await repair(raw, diagnostics)
                continue
            trimmed = _trim_display_strings(raw, exc)
            if trimmed is not None:
                try:
                    result = model.model_validate_json(trimmed)
                except ValidationError:
                    pass
                else:
                    logger.info(
                        "structured_display_trimmed", model=model.__name__, errors=diagnostics
                    )
                    return result
            logger.warning(
                "structured_invalid_output",
                model=model.__name__,
                errors=diagnostics[:12],
                length=len(raw),
                head=raw[:300],
                tail=raw[-300:],
            )
            raise AIProviderError("invalid_output", diagnostics=diagnostics) from None
    raise AssertionError("unreachable")
