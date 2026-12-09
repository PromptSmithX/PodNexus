from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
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
    evidence_max_excerpt_chars: int = Field(2000, ge=1, le=2000)


@lru_cache
def get_settings() -> Settings:
    return Settings()
