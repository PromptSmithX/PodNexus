from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ValidationError

from app.ai.base import AIProviderError


async def validate_structured[T: BaseModel](
    raw: str,
    model: type[T],
    *,
    repair: Callable[[str, list[str]], Awaitable[str]] | None = None,
) -> T:
    """Validate once, optionally repair once; diagnostics contain no input values."""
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
            raise AIProviderError("invalid_output", diagnostics=diagnostics) from None
    raise AssertionError("unreachable")
