"""Typed service failures consumed by the HTTP API."""

from typing import Any


class RunControlError(Exception):
    code = "run_control_error"
    status_code = 400

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class RunNotPermitted(RunControlError):
    code = "run_not_permitted"
    status_code = 403


class RunConflict(RunControlError):
    code = "run_conflict"
    status_code = 409


class RunInvalid(RunControlError):
    code = "run_invalid"
    status_code = 422


class RunNotFound(RunControlError):
    code = "run_not_found"
    status_code = 404
