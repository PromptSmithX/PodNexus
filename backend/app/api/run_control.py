"""Replaceable boundary to the queue service; no queue logic belongs to API routes."""

from collections.abc import Callable
from importlib import import_module
from typing import Annotated, Any, Protocol, cast
from uuid import UUID

from fastapi import Depends
from sqlalchemy.orm import Session

from app.models import CrawlJob, CrawlRun
from app.schemas.api import CrawlRunCreate


class RunControl(Protocol):
    def create_run(self, session: Session, body: CrawlRunCreate, *, actor: str) -> CrawlRun: ...

    def cancel_run(
        self, session: Session, run_id: UUID, *, reason: str | None, actor: str
    ) -> CrawlRun: ...

    def retry_job(
        self, session: Session, job_id: UUID, *, reason: str | None, actor: str
    ) -> CrawlJob: ...


class ServiceRunControl:
    def create_run(self, session: Session, body: CrawlRunCreate, *, actor: str) -> CrawlRun:
        return cast(
            CrawlRun, import_module("app.jobs.service").create_run(session, body, actor=actor)
        )

    def cancel_run(
        self, session: Session, run_id: UUID, *, reason: str | None, actor: str
    ) -> CrawlRun:
        return cast(
            CrawlRun,
            import_module("app.jobs.service").cancel_run(
                session, run_id, reason=reason, actor=actor
            ),
        )

    def retry_job(
        self, session: Session, job_id: UUID, *, reason: str | None, actor: str
    ) -> CrawlJob:
        return cast(
            CrawlJob,
            import_module("app.jobs.service").retry_job(
                session, job_id, reason=reason, actor=actor
            ),
        )


def get_run_control() -> RunControl:
    return ServiceRunControl()


Controller = Annotated[RunControl, Depends(get_run_control)]


class RunControlFailure(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: Any) -> None:
        self.status_code, self.code, self.message, self.details = (
            status_code,
            code,
            message,
            details,
        )


def invoke[T](session: Session, action: Callable[[], T]) -> T:
    try:
        result = action()
        session.commit()
        return result
    except Exception as exc:
        session.rollback()
        status = getattr(exc, "status_code", None)
        code = getattr(exc, "code", None)
        message = getattr(exc, "message", None)
        if status in (403, 404, 409, 422) and isinstance(code, str) and isinstance(message, str):
            raise RunControlFailure(status, code, message, getattr(exc, "details", None)) from exc
        raise
