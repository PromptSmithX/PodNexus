from datetime import datetime
from typing import Literal

from pydantic import Field

from app.core.settings import Settings
from app.crawlers.base.errors import AccessDenied
from app.schemas.api import PermissionScope, RateLimit
from app.schemas.enums import AccessStatus, CrawlLevel
from app.schemas.extraction import Contract

ResourceKind = Literal["page", "image", "raw", "screenshot"]


class SourcePolicy(Contract):
    access_status: AccessStatus = AccessStatus.APPROVED
    permission_ref: str | None = None
    approved_by: str | None = None
    expires_at: datetime | None = None
    permission_scope: PermissionScope = Field(
        default_factory=lambda: PermissionScope(
            levels=list(CrawlLevel), images=True, raw_storage=True, screenshots=False
        )
    )
    rate_limit: RateLimit | None = Field(
        default_factory=lambda: RateLimit(requests_per_second=1.0, max_requests_per_run=1000)
    )
    allowed_hosts: list[str] = Field(default_factory=list)
    image_cdn_hosts: list[str] = Field(default_factory=list)
    browser_asset_hosts: list[str] = Field(default_factory=list)


class AccessGate:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def check(
        self, policy: SourcePolicy, level: CrawlLevel, resource: ResourceKind = "page"
    ) -> None:
        """Live crawling only requires the global CRAWL_LIVE_ENABLED switch.

        Source approval/permission-scope checks were removed by the project owner
        (permission is handled outside the system). SSRF guarding (UrlGuard) and
        rate limiting still apply.
        """
        del policy, level, resource
        if not self.settings.crawl_live_enabled:
            raise AccessDenied("live crawling is disabled")
