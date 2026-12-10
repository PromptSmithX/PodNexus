from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue, SecretStr

from app.schemas.enums import BlockerCode, RunProfile
from app.schemas.extraction import Contract, DecimalString

ConnectionProvider = Literal["gemini", "printify", "muse"]


class ConnectionStatusV1(Contract):
    provider: ConnectionProvider
    state: Literal["not_configured", "connected", "needs_login", "error", "unverified"]
    configured: bool
    last_checked_at: datetime | None = None
    last_ok_at: datetime | None = None
    detail: str
    action: str


class ConnectionUpdateV1(Contract):
    secret: SecretStr | None = None
    settings: dict[str, str] = Field(default_factory=dict)


class ReadinessItemV1(Contract):
    key: str
    ok: bool | None
    code: BlockerCode | None = None
    message: str
    action: str


class BudgetSettingsV1(Contract):
    gemini_run_usd: DecimalString = Field(ge=0)
    gemini_daily_usd: DecimalString = Field(ge=0)
    gemini_max_call_usd: DecimalString = Field(ge=0)
    muse_max_per_run: int = Field(ge=0, le=400)
    muse_max_per_day: int = Field(ge=0)
    live_approved: bool


class LayraReadinessV1(Contract):
    exporter_ready: bool
    importer: Literal["pending"] = "pending"


class SetupStatusV1(Contract):
    connections: list[ConnectionStatusV1]
    readiness: list[ReadinessItemV1]
    budgets: BudgetSettingsV1
    live_approved: bool
    can_run_pilot: bool
    run_disabled_reason: str | None = None
    layra: LayraReadinessV1


class SupplierSyncRunV1(Contract):
    id: UUID
    supplier_id: UUID
    connector: str
    status: Literal["queued", "running", "succeeded", "partial", "failed", "blocked"]
    trigger: Literal["manual", "schedule", "run"]
    workflow_run_id: UUID | None = None
    checkpoint: dict[str, JsonValue] = Field(default_factory=dict)
    counters: dict[str, JsonValue] = Field(default_factory=dict)
    error: dict[str, JsonValue] | None = None
    attempt: int = Field(ge=0)
    available_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AutomationScheduleV1(Contract):
    enabled: bool
    profile: RunProfile
    cron: str = Field(min_length=1, max_length=100)
    timezone: str = Field(min_length=1, max_length=100)
    daily_idea_target: int = Field(ge=1, le=100)
    production_quota: int = Field(ge=0, le=100)
