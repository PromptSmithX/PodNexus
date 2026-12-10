from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    database_url: str = "postgresql+psycopg://pod:pod@localhost:5432/pod"
    object_storage_backend: Literal["local"] = "local"
    object_storage_path: Path = Path("data/objects")
    muse_host_url: str = "http://host.docker.internal:47830"
    muse_host_token_file: Path = Path("/run/muse-host/token")
    muse_provider: Literal["host", "mock"] = "host"
    muse_poll_deadline_seconds: float = Field(900, gt=0)
    crawl_live_enabled: bool = False
    crawl_default_concurrency: int = Field(1, ge=1)
    crawl_scheduler_enabled: bool = False
    crawl_max_attempts: int = Field(3, ge=1)
    app_timezone: str = "Asia/Ho_Chi_Minh"
    crawl_max_response_bytes: int = Field(5_000_000, ge=1)
    crawl_max_image_bytes: int = Field(10_000_000, ge=1)
    crawl_timeout_seconds: float = Field(30, gt=0)
    crawl_max_redirects: int = Field(5, ge=0)
    # Sent on every crawler request so the site can recognise (and allowlist) this crawler.
    crawl_user_agent: str = "POD-Market-Intelligence-Crawler/0.1"
    # Live requests to one source are spaced by a random delay in [min, max] seconds (never
    # shorter than the source's 1/requests_per_second) so the crawler does not trip 429s.
    crawl_min_delay_seconds: float = Field(3, ge=0)
    crawl_max_delay_seconds: float = Field(8, ge=0)
    # After a 429 every job of that source waits max(Retry-After, random cooldown in range).
    crawl_rate_limit_cooldown_min_seconds: float = Field(60, ge=0)
    crawl_rate_limit_cooldown_max_seconds: float = Field(180, ge=0)
    evidence_max_excerpt_chars: int = Field(2000, ge=1, le=2000)
    ai_live_enabled: bool = False
    ai_workflow_enabled: bool = False
    ai_vision_provider: Literal["mock", "gemini"] = "mock"
    ai_vision_model: str | None = None
    ai_reasoning_provider: Literal["mock", "gemini"] = "mock"
    ai_reasoning_model: str | None = None
    ai_image_provider: Literal["mock", "muse"] = "mock"
    gemini_api_key: SecretStr | None = None
    ai_daily_budget_usd: Decimal = Field(Decimal(0), ge=0)
    ai_run_budget_usd: Decimal = Field(Decimal(0), ge=0)
    ai_gemini_max_cost_per_call_usd: Decimal | None = Field(None, gt=0)
    ai_gemini_price_input_per_mtok_usd: Decimal | None = Field(None, ge=0)
    ai_gemini_price_output_per_mtok_usd: Decimal | None = Field(None, ge=0)
    ai_max_images_per_idea: int = Field(2, ge=0)
    ai_max_attempts: int = Field(3, ge=1)
    ai_request_timeout_seconds: float = Field(60, gt=0)
    workflow_scheduler_enabled: bool = False
    workflow_schedule_cron: str | None = None


def ai_live_ready(settings: Settings) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if not settings.ai_live_enabled:
        reasons.append("ai_live_disabled")
    if not settings.gemini_api_key or not settings.gemini_api_key.get_secret_value().strip():
        reasons.append("gemini_key_missing")
    if not settings.ai_vision_model or not settings.ai_vision_model.strip():
        reasons.append("vision_model_missing")
    if not settings.ai_reasoning_model or not settings.ai_reasoning_model.strip():
        reasons.append("reasoning_model_missing")
    if settings.ai_daily_budget_usd <= 0 or settings.ai_run_budget_usd <= 0:
        reasons.append("budget_zero")
    if settings.ai_gemini_max_cost_per_call_usd is None:
        reasons.append("price_cap_missing")
    return not reasons, reasons


@lru_cache
def get_settings() -> Settings:
    return Settings()
