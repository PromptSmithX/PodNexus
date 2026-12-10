"""Throttled health and scheduling hooks for the existing worker."""

import time
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import utcnow
from app.setup.state import save_setting


class WorkerSetupHooks:
    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.heartbeat_at = float("-inf")
        self.scheduler_at = float("-inf")

    def tick(self, sessions: Callable[[], Session], settings: Settings, owner: str) -> None:
        now = self.clock()
        if now - self.heartbeat_at >= 15:
            with sessions() as session, session.begin():
                save_setting(
                    session,
                    "worker_heartbeat",
                    {"owner": owner, "at": utcnow().isoformat()},
                    actor=owner,
                )
            self.heartbeat_at = now
        if now - self.scheduler_at >= 30:
            from app.workflows.scheduler import WorkflowScheduler

            WorkflowScheduler(sessions, settings=settings).tick()
            self.scheduler_at = now
