"""Shared stage execution context and transactional counter helpers."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.registry import Providers
from app.core.settings import Settings
from app.models import WorkflowRun, utcnow
from app.schemas.workflow import RunCountersV2
from app.storage import ObjectStore
from app.workflows.contracts import ServiceRegistry


@dataclass
class StageResult:
    output_refs: dict[str, Any]
    deferred: bool = False
    defer_seconds: float = 1.0
    ambiguous: bool = False
    reason_code: str | None = None
    blocked_reason: str | None = None


@dataclass(frozen=True)
class StageContext:
    sessions: Callable[[], Session]
    settings: Settings
    store: ObjectStore
    registry: ServiceRegistry
    providers: Providers
    owner: str
    clock: Callable[[], datetime] = utcnow


def increment_counters(session: Session, run_id: UUID, **deltas: int) -> RunCountersV2:
    """Atomically increment RunCountersV2 fields on the locked WorkflowRun row."""
    run = session.scalars(
        select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update()
    ).one()
    counters = RunCountersV2.model_validate(run.counters or {})
    updates: dict[str, int] = {}
    for field, delta in deltas.items():
        if delta:
            updates[field] = max(0, getattr(counters, field) + delta)
    if updates:
        counters = counters.model_copy(update=updates)
        run.counters = counters.model_dump(mode="json")
        session.flush()
    return counters
