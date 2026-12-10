from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import AppSetting, utcnow


def read_setting(session: Session, key: str, default: Any = None) -> Any:
    row = session.get(AppSetting, key)
    return row.value if row else default


def save_setting(session: Session, key: str, value: Any, *, actor: str = "setup") -> None:
    session.execute(
        insert(AppSetting)
        .values(key=key, value=value, updated_by=actor, updated_at=utcnow())
        .on_conflict_do_update(
            index_elements=[AppSetting.key],
            set_={"value": value, "updated_by": actor, "updated_at": utcnow()},
        )
    )
    session.expire_all()
