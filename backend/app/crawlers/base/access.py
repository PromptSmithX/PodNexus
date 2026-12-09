from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from app.core.settings import Settings
from app.crawlers.base.errors import AccessDenied, PolicyBlocked
from app.schemas.api import PermissionScope, RateLimit
from app.schemas.enums import AccessStatus, CrawlLevel
from app.schemas.extraction import Contract

ResourceKind = Literal["page", "image", "raw", "screenshot"]


class SourcePolicy(Contract):
    access_status: AccessStatus = AccessStatus.PENDING
    permission_ref: str | None = None
    approved_by: str | None = None
    expires_at: datetime | None = None
    permission_scope: PermissionScope = Field(default_factory=PermissionScope)
    rate_limit: RateLimit | None = None
    allowed_hosts: list[str] = Field(default_factory=list)
    image_cdn_hosts: list[str] = Field(default_factory=list)


class AccessGate:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def check(
        self, policy: SourcePolicy, level: CrawlLevel, resource: ResourceKind = "page"
    ) -> None:
        if not self.settings.crawl_live_enabled:
            raise AccessDenied("live crawling is disabled")
        if policy.access_status != AccessStatus.APPROVED:
            raise AccessDenied("source is not approved")
        if policy.expires_at is not None and policy.expires_at <= datetime.now(UTC):
            raise AccessDenied("source permission expired")
        if not policy.permission_ref or not policy.approved_by or policy.rate_limit is None:
            raise AccessDenied("approval evidence, approver and rate limit are required")
        if level not in policy.permission_scope.levels:
            raise PolicyBlocked("requested crawl level is outside permission scope")
        allowed = {
            "page": True,
            "image": policy.permission_scope.images,
            "raw": policy.permission_scope.raw_storage,
            "screenshot": policy.permission_scope.screenshots,
        }
        if not allowed[resource]:
            raise PolicyBlocked("requested resource is outside permission scope")
