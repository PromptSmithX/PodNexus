from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, SecretStr
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from app.core.secrets_file import read_secrets, secrets_path


class SetupSecretsSource(PydanticBaseSettingsSource):
    def __init__(self, settings_cls: type[BaseSettings], path: Path) -> None:
        super().__init__(settings_cls)
        self.path = path

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return self().get(field_name), field_name, False

    def __call__(self) -> dict[str, str]:
        return read_secrets(self.path)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        path = Path(init_settings().get("podnexus_secrets_file", secrets_path()))
        setup_source = SetupSecretsSource(settings_cls, path)
        return init_settings, setup_source, env_settings, dotenv_settings, file_secret_settings

    printify_api_token: SecretStr | None = None
    printify_api_base: str = "https://api.printify.com"
    printify_user_agent: str = "PodNexus/0.1"
    printify_sync_interval_hours: int = Field(24, ge=1)
    printify_target_market: str = "US"
    printify_max_concurrency: int = Field(2, ge=1)
    # Images waiting on Muse across all runs; more triggers Muse rate limits.
    muse_max_in_flight: int = Field(4, ge=1)
    muse_max_repeat: int = Field(4, ge=1, le=4)
    printify_min_delay_seconds: float = Field(0.5, ge=0)
    printify_max_delay_seconds: float = Field(1.5, ge=0)
    printify_max_requests_per_sync: int = Field(2000, ge=1)
    podnexus_secrets_file: Path = Path("data/secrets/podnexus.env")
    daily_idea_target: int = Field(100, ge=1, le=100)
    muse_max_submissions_per_run: int = Field(0, ge=0)
    muse_max_submissions_per_day: int = Field(0, ge=0)
    artwork_qa_retry_max: int = Field(1, ge=0)
    artwork_max_canvas_px: int = Field(9000, ge=1, le=9000)
    # Test budget cap: 0 = unlimited. Env ARTWORK_MAX_OPTIONS_PER_LAYER.
    artwork_max_options_per_layer: int = Field(0, ge=0)
    # Gemini self-review + repair rounds for the Muse prompts; 0 disables the review.
    artwork_prompt_review_rounds: int = Field(0, ge=0, le=5)
    # Gemini originality review + plan revision rounds for layer options; 0 disables it.
    artwork_option_review_rounds: int = Field(0, ge=0, le=5)
    public_ui_url: str = "http://localhost:3000"

    app_env: str = "development"
    database_url: str = "postgresql+psycopg://pod:pod@localhost:5432/pod"
    object_storage_backend: Literal["local"] = "local"
    object_storage_path: Path = Path("data/objects")
    muse_host_url: str = "http://host.docker.internal:47830"
    muse_host_token_file: Path = Path("/run/muse-host/token")
    muse_provider: Literal["host", "mock"] = "host"
    muse_poll_deadline_seconds: float = Field(900, gt=0)
    # How long a Muse job marked needs_review is watched before it counts as ambiguous.
    muse_review_grace_seconds: float = Field(300, ge=0)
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
    # Proactive rolling request cap per minute and adaptive AIMD backoff after 429s (0 disables cap).
    crawl_max_requests_per_minute: int = Field(10, ge=0)
    crawl_adaptive_backoff_factor: float = Field(2.0, ge=1.0)
    crawl_adaptive_max_multiplier: float = Field(6.0, ge=1.0)
    crawl_adaptive_decay_successes: int = Field(5, ge=1)
    # Defer jobs back to RETRY_WAIT instead of sleeping in-place when cooldown exceeds this.
    crawl_defer_cooldown_threshold_seconds: float = Field(15.0, ge=0)
    evidence_max_excerpt_chars: int = Field(2000, ge=1, le=2000)
    ai_live_enabled: bool = False
    ai_workflow_enabled: bool = False
    ai_vision_provider: Literal["mock", "gemini"] = "mock"
    ai_vision_model: str | None = None
    ai_reasoning_provider: Literal["mock", "gemini"] = "mock"
    ai_reasoning_model: str | None = None
    ai_image_provider: Literal["mock", "muse"] = "mock"
    gemini_api_key: SecretStr | None = None
    # Owner decision 2026-12-10: when true no USD or Muse cap is enforced; usage is still recorded.
    ai_budget_unlimited: bool = False
    ai_daily_budget_usd: Decimal = Field(Decimal(0), ge=0)
    ai_run_budget_usd: Decimal = Field(Decimal(0), ge=0)
    ai_gemini_max_cost_per_call_usd: Decimal | None = Field(None, gt=0)
    ai_gemini_price_input_per_mtok_usd: Decimal | None = Field(None, ge=0)
    ai_gemini_price_output_per_mtok_usd: Decimal | None = Field(None, ge=0)
    ai_max_images_per_idea: int = Field(2, ge=0)
    ai_max_attempts: int = Field(3, ge=1)
    ai_request_timeout_seconds: float = Field(60, gt=0)
    # Gemini 3 thinking depth for the reasoning model (minimal/low/medium/high); None = default.
    ai_reasoning_thinking_level: str | None = None
    # Reasoning calls move to this model when the main one answers 503 (overloaded).
    ai_reasoning_fallback_model: str | None = None
    workflow_scheduler_enabled: bool = False
    workflow_schedule_cron: str | None = None
    workflow_skip_photo_upload: bool = True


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
    if not settings.ai_budget_unlimited:
        if settings.ai_daily_budget_usd <= 0 or settings.ai_run_budget_usd <= 0:
            reasons.append("budget_zero")
        if settings.ai_gemini_max_cost_per_call_usd is None:
            reasons.append("price_cap_missing")
    return not reasons, reasons


@lru_cache(maxsize=1)
def _cached_settings(path: str, mtime_ns: int | None, size: int | None) -> Settings:
    return Settings()


def get_settings() -> Settings:
    path = secrets_path()
    try:
        stat = path.stat()
        stamp, size = stat.st_mtime_ns, stat.st_size
    except FileNotFoundError:
        stamp, size = None, None
    return _cached_settings(str(path.absolute()), stamp, size)


get_settings.cache_clear = _cached_settings.cache_clear  # type: ignore[attr-defined]
