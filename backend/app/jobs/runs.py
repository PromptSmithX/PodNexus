"""Run lifecycle and actual, transactionally refreshed job counters."""

from collections import Counter
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CrawlJob, CrawlRun, utcnow
from app.schemas.api import RunCounters
from app.schemas.enums import JobState, JobType, RunState

ACTIVE_RUNS = (RunState.QUEUED, RunState.RUNNING)
PENDING_JOBS = (JobState.QUEUED, JobState.RETRY_WAIT, JobState.RUNNING)


def refresh_run(session: Session, run: CrawlRun, *, now: datetime | None = None) -> None:
    """Refresh counts under the run lock; event counts are maintained by handlers."""
    session.flush()
    counts = Counter(
        dict(
            session.execute(
                select(CrawlJob.state, func.count())
                .where(CrawlJob.run_id == run.id)
                .group_by(CrawlJob.state)
            ).all()
        )
    )
    counters = RunCounters.model_validate(run.counters).model_dump()
    for state in JobState:
        counters[state.value] = counts[state]
    counters["extracted"] = (
        session.scalar(
            select(func.count())
            .select_from(CrawlJob)
            .where(
                CrawlJob.run_id == run.id,
                CrawlJob.job_type == JobType.EXTRACT_PRODUCT,
                CrawlJob.state.in_([JobState.SUCCEEDED, JobState.PARTIAL]),
            )
        )
        or 0
    )
    run.counters = counters
    if run.status in {RunState.CANCELED, RunState.BLOCKED}:
        run.finished_at = run.finished_at or now or utcnow()
    elif any(counts[state] for state in PENDING_JOBS):
        run.status = RunState.RUNNING if run.started_at else RunState.QUEUED
        run.finished_at = None
    else:
        good = counts[JobState.SUCCEEDED] + counts[JobState.PARTIAL]
        bad = counts[JobState.FAILED] + counts[JobState.PARTIAL]
        if counts[JobState.BLOCKED]:
            run.status = RunState.BLOCKED
        elif good and bad:
            run.status = RunState.PARTIAL
        elif bad:
            run.status = RunState.FAILED
        else:
            run.status = RunState.SUCCEEDED
        run.finished_at = now or utcnow()


def add_events(run: CrawlRun, **events: int) -> None:
    counters = RunCounters.model_validate(run.counters).model_dump()
    for name, increment in events.items():
        counters[name] += increment
    run.counters = counters
