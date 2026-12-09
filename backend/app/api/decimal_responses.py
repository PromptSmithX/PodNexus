"""Canonical Decimal representation for typed API responses, without changing stored values."""

from collections.abc import Callable
from decimal import Decimal
from functools import wraps
from typing import Any

from pydantic import BaseModel


class ResponseDecimal(Decimal):
    """Retain exact Decimal arithmetic while satisfying the frozen str-based serializer."""

    def __str__(self) -> str:
        if self.is_zero():
            return "0"
        plain = format(self, "f")
        return plain.rstrip("0").rstrip(".") if "." in plain else plain


def canonical_decimal_values(value: Any) -> Any:
    """Copy the validated response tree; only Decimal values acquire a new representation.

    Decimal.normalize() can round under the active context and str(Decimal) can use
    exponents. The response-only subtype avoids both while preserving the schema's
    Decimal fields and the normal FastAPI response validation/serialization path.
    """
    if isinstance(value, Decimal):
        return ResponseDecimal(value)
    if isinstance(value, BaseModel):
        return value.model_copy(
            update={
                name: canonical_decimal_values(getattr(value, name))
                for name in type(value).model_fields
            }
        )
    if isinstance(value, dict):
        return {key: canonical_decimal_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [canonical_decimal_values(item) for item in value]
    if isinstance(value, tuple):
        return tuple(canonical_decimal_values(item) for item in value)
    return value


def decimal_response[**P, T](query: Callable[P, T]) -> Callable[P, T]:
    @wraps(query)
    def converted(*args: P.args, **kwargs: P.kwargs) -> T:
        result: T = canonical_decimal_values(query(*args, **kwargs))
        return result

    return converted
