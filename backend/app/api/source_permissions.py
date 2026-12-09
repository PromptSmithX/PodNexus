"""Audited source permission mutations, called only after admin authentication."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import SourcePermissionAudit
from app.schemas.api import SourceDetail, SourcePatch
from app.services.queries.operations import require_source, source_item

POLICY_FIELDS = {
    "access_status",
    "permission_ref",
    "permission_scope",
    "approved_by",
    "expires_at",
    "rate_limit",
    "retention_policy",
}


def patch_source(session: Session, identity: UUID, body: SourcePatch, actor: str) -> SourceDetail:
    source = require_source(session, identity, lock=True)
    supplied = body.model_fields_set - {"reason"}
    if any(
        getattr(body, name) is None
        for name in supplied & {"config", "access_status", "permission_scope"}
    ):
        raise HTTPException(422, "config, access_status and permission_scope cannot be null")
    if "approved_by" in supplied and body.approved_by != actor:
        raise HTTPException(422, "approved_by must equal the authenticated admin identity")
    before = source_item(session, source).model_dump(mode="json", include=POLICY_FIELDS)
    changes = body.model_dump(mode="json", include=supplied)
    permission_changed = any(
        before[key] != value for key, value in changes.items() if key in POLICY_FIELDS
    )
    if permission_changed and (body.reason is None or not body.reason.strip()):
        raise HTTPException(422, "A non-empty reason is required for permission changes")
    for key in supplied:
        value = getattr(body, key)
        # Datetime and Enum must retain their Python types for SQLAlchemy.
        setattr(
            source, key, value.model_dump(mode="json") if hasattr(value, "model_dump") else value
        )
    if permission_changed:
        source.approved_by = actor
    source.updated_at = datetime.now(UTC)
    session.flush()
    result = source_item(session, source)
    if permission_changed:
        session.add(
            SourcePermissionAudit(
                source_id=identity,
                changed_by=actor,
                reason=body.reason.strip() if body.reason else "",
                previous_policy=before,
                new_policy=result.model_dump(mode="json", include=POLICY_FIELDS),
            )
        )
    session.commit()
    return result
