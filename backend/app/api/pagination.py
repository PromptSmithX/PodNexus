"""Opaque keyset cursors. Ascending UUID breaks ties; NULL always sorts last."""

import base64
import binascii
import hashlib
import json
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal, DecimalException
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Select, and_, or_
from sqlalchemy.orm import Session

from app.schemas.api import Page


def cursor_scope(name: str, filters: object = None) -> str:
    raw = json.dumps([name, filters], default=str, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def paginate[T](
    session: Session,
    statement: Select[*tuple[Any, ...]],
    key: Any,
    identity: Any,
    *,
    scope: str,
    limit: int,
    cursor: str | None,
    convert: Callable[[Any], T],
    descending: bool = False,
) -> Page[T]:
    if cursor is not None:
        try:
            if len(cursor) > 4096:
                raise ValueError
            payload = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
            if (
                not isinstance(payload, list)
                or len(payload) != 3
                or payload[0] != scope
                or not isinstance(payload[2], str)
            ):
                raise ValueError
            value, row_id = payload[1], UUID(payload[2])
            if value is None:
                after = and_(key.is_(None), identity > row_id)
            else:
                kind = key.type.python_type
                if kind is datetime:
                    value = datetime.fromisoformat(value)
                    if value.tzinfo is None:
                        raise ValueError
                elif kind is Decimal:
                    value = Decimal(value)
                    if not value.is_finite():
                        raise ValueError
                else:
                    value = kind(value)
                after = or_(
                    key.is_(None),
                    key < value if descending else key > value,
                    and_(key == value, identity > row_id),
                )
            statement = statement.where(after)
        except (ValueError, TypeError, KeyError, binascii.Error, OverflowError, DecimalException):
            raise HTTPException(422, "Invalid or incompatible pagination cursor") from None
    order = key.desc() if descending else key.asc()
    rows = session.execute(
        statement.add_columns(key.label("_cursor_key"), identity.label("_cursor_id"))
        .order_by(None)
        .order_by(order.nulls_last(), identity.asc())
        .limit(limit + 1)
    ).all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = None
    if has_more:
        last = rows[-1]
        raw = json.dumps([scope, last[-2], str(last[-1])], default=str, separators=(",", ":"))
        next_cursor = base64.urlsafe_b64encode(raw.encode()).decode()
    return Page[T](
        items=[convert(row) for row in rows],
        next_cursor=next_cursor,
        has_more=has_more,
        limit=limit,
    )
