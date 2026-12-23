from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue, model_validator

from app.schemas.enums import (
    AccessStatus,
    Coverage,
    CrawlLevel,
    DataOrigin,
    ExtractionStatus,
    JobState,
    JobType,
    RunState,
)
from app.schemas.extraction import (
    Contract,
    DeepCrawlBudget,
    ExtractedVariant,
    FieldDiagnostic,
    ImageMeta,
    MarketContext,
    MarketSignals,
    PersonalizationSchema,
    PhysicalSpec,
)


class Page[T](Contract):
    items: list[T]
    next_cursor: str | None
    has_more: bool
    limit: int = Field(25, ge=1, le=100)


class ErrorEnvelope(Contract):
    code: str
    message: str
    details: JsonValue = None
    request_id: str


class PermissionScope(Contract):
    levels: list[CrawlLevel] = Field(default_factory=list)
    images: bool = False
    raw_storage: bool = False
    screenshots: bool = False


class RateLimit(Contract):
    requests_per_second: float = Field(gt=0)
    max_requests_per_run: int = Field(ge=1)


class RetentionPolicy(Contract):
    raw_days: int | None = Field(None, ge=0)
    image_days: int | None = Field(None, ge=0)
    screenshot_days: int | None = Field(None, ge=0)


# Applied when a source has no retention policy of its own (approval workflow removed).
DEFAULT_RETENTION_POLICY = {"raw_days": 30, "image_days": 180, "screenshot_days": 30}


class SourceConfig(Contract):
    seed_collection_urls: list[str] = Field(default_factory=list)
    allowed_hosts: list[str] = Field(default_factory=list)
    image_cdn_hosts: list[str] = Field(default_factory=list)
    # Hosts a live browser may load scripts/assets from (e.g. personalization apps).
    browser_asset_hosts: list[str] = Field(default_factory=list)
    selector_version: str | None = None
    deep_crawl_budget: DeepCrawlBudget = Field(default_factory=DeepCrawlBudget)
    schedule: str | None = None
    timezone: str = "Asia/Ho_Chi_Minh"


class RunCounters(Contract):
    discovered: int = 0
    deduped: int = 0
    extracted: int = 0
    partial: int = 0
    failed: int = 0
    blocked: int = 0
    queued: int = 0
    running: int = 0
    succeeded: int = 0
    canceled: int = 0
    retry_wait: int = 0
    images_downloaded: int = 0


class RunListItem(Contract):
    id: UUID
    source_id: UUID
    levels: list[CrawlLevel]
    trigger: str
    mode: Literal["fixture", "live"]
    data_origin: DataOrigin
    fixture_set: str | None
    status: RunState
    counters: RunCounters
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    policy_version: str | None


class JobError(Contract):
    code: str
    message: str
    retryable: bool
    details: JsonValue = None


class SourceListItem(Contract):
    id: UUID
    domain: str
    access_status: AccessStatus
    permission_scope: PermissionScope
    expires_at: datetime | None
    selector_version: str | None
    latest_run: RunListItem | None
    latest_success_at: datetime | None
    last_error: JobError | None
    live_enabled: bool


class SourceDetail(SourceListItem):
    config: SourceConfig
    permission_ref: str | None
    approved_by: str | None
    rate_limit: RateLimit | None
    retention_policy: RetentionPolicy | None
    created_at: datetime
    updated_at: datetime


class SourcePatch(Contract):
    config: SourceConfig | None = None
    access_status: AccessStatus | None = None
    permission_ref: str | None = None
    permission_scope: PermissionScope | None = None
    approved_by: str | None = None
    expires_at: datetime | None = None
    rate_limit: RateLimit | None = None
    retention_policy: RetentionPolicy | None = None
    reason: str | None = None


class CollectionItem(Contract):
    id: UUID
    source_id: UUID
    canonical_url: str
    title: str | None
    product_count: int
    data_origin: DataOrigin
    first_seen_at: datetime
    last_seen_at: datetime


class CrawlLimits(Contract):
    max_products: int = Field(20, ge=1, le=10000)
    max_pages: int = Field(2, ge=1, le=1000)
    deep_crawl_budget: DeepCrawlBudget = Field(default_factory=DeepCrawlBudget)


class CrawlRunCreate(Contract):
    source_id: UUID
    mode: Literal["fixture", "live"] = "fixture"
    levels: list[CrawlLevel] = Field(
        default_factory=lambda: [CrawlLevel.DISCOVERY, CrawlLevel.DETAIL], min_length=1
    )
    collection_ids: list[UUID] = Field(default_factory=list)
    limits: CrawlLimits = Field(default_factory=CrawlLimits)
    fixture_set: str | None = Field(None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")

    @model_validator(mode="after")
    def valid_mode(self) -> "CrawlRunCreate":
        if self.mode == "fixture" and self.fixture_set is None:
            raise ValueError("fixture_set required for fixture mode")
        if self.mode == "live" and self.fixture_set is not None:
            raise ValueError("fixture_set must be null in live mode")
        if len(set(self.levels)) != len(self.levels):
            raise ValueError("levels must be unique")
        return self


class CrawlRunAccepted(Contract):
    id: UUID
    status: Literal["queued"] = "queued"


class JobItem(Contract):
    id: UUID
    run_id: UUID
    data_origin: DataOrigin
    job_type: JobType
    target_url: str
    state: JobState
    attempt: int
    max_attempts: int
    available_at: datetime
    lease_until: datetime | None
    last_error: JobError | None
    priority: int
    created_at: datetime
    updated_at: datetime


class CrawlRunDetail(RunListItem):
    limits: CrawlLimits
    collection_ids: list[UUID]
    jobs: Page[JobItem]
    errors: list[JobError]
    total_jobs: int | None


class CancelRunRequest(Contract):
    reason: str | None = None


class RetryJobRequest(Contract):
    reason: str | None = None


class ProductListItem(Contract):
    id: UUID
    source_id: UUID
    source_domain: str
    canonical_url: str
    source_url: str
    title: str | None
    thumbnail_url: str | None = None
    product_tags: list[str] = Field(default_factory=list)
    personalization_kind: str = "none"
    has_photo_upload: bool = False
    is_prompt_eligible: bool = True
    hero_image: ImageMeta | None
    product_type: str | None
    material: str | None
    shape: str | None
    latest_market_snapshot: MarketSignals | None
    extraction_status: ExtractionStatus
    personalization_coverage: Coverage
    has_personalization: bool | None
    data_origin: DataOrigin
    first_seen_at: datetime
    last_seen_at: datetime
    merge_conflict: bool


class NormalizedPersonalizationOption(Contract):
    id: UUID
    field_id: UUID
    option_key: str
    label: str
    image_url: str | None
    color_hex: str | None
    is_default: bool
    display_order: int


class NormalizedPersonalizationField(Contract):
    id: UUID
    field_key: str
    label: str
    field_type: str
    parent_option_id: UUID | None
    parent_option_label: str | None = None
    repeat_by_field_id: UUID | None
    is_repeatable: bool
    repeat_min: int | None
    repeat_max: int | None
    required: bool | None
    max_length: int | None
    default_value: str | None
    placeholder: str | None
    display_order: int
    options: list[NormalizedPersonalizationOption] = Field(default_factory=list)


class ProductDetail(ProductListItem):
    external_product_id: str | None
    handle: str | None
    description_text: str | None
    description_raw_ref: str | None
    vendor: str | None
    source_product_type: str | None
    tags: list[str] | None
    published_at: datetime | None
    market_context: MarketContext
    collections: list[CollectionItem]
    variants: list[ExtractedVariant]
    physical_spec: PhysicalSpec | None
    missing_fields: list[str]
    diagnostics: list[FieldDiagnostic]
    fields: list[NormalizedPersonalizationField] = Field(default_factory=list)
    parser_version: str | None
    selector_version: str | None


class SnapshotItem(MarketSignals):
    id: UUID
    product_id: UUID
    context_key: str
    data_origin: DataOrigin


class ImageItem(ImageMeta):
    data_origin: DataOrigin


class PersonalizationResponse(Contract):
    product_id: UUID
    version: int | None
    content_hash: str | None
    captured_at: datetime | None
    data_origin: DataOrigin
    personalization: PersonalizationSchema | None
    fields: list[NormalizedPersonalizationField] = Field(default_factory=list)
    has_photo_upload: bool = False
    is_prompt_eligible: bool = True
    personalization_kind: str = "none"


class OriginSummary(Contract):
    data_origin: DataOrigin
    unique_products: int
    newly_discovered: int
    detail_complete: int
    detail_partial: int
    personalization_observed: int
    jobs_failed: int
    jobs_blocked: int
    counters: RunCounters
    missing_fields: dict[str, int]
    last_updated_at: datetime | None


class DashboardSummary(Contract):
    from_at: datetime | None
    to_at: datetime | None
    by_origin: list[OriginSummary]
    sources: list[SourceListItem]
    recent_runs: list[RunListItem]
    errors: list[JobError]


class HealthResponse(Contract):
    status: Literal["ok", "degraded"]
    liveness: Literal["ok"] = "ok"
    database: Literal["ready", "unavailable"]


class DiscoverCollectionPayload(Contract):
    collection_id: UUID | None = None
    collection_url: str
    cursor: str | None = None
    page: int = Field(1, ge=1)
    visited_cursors: list[str] = Field(default_factory=list)


class ExtractProductPayload(Contract):
    product_url: str
    product_id: UUID | None = None
    collection_id: UUID | None = None
    market_context: MarketContext = Field(default_factory=MarketContext)


class ExtractPersonalizationPayload(Contract):
    product_url: str
    product_id: UUID
    budget: DeepCrawlBudget = Field(default_factory=DeepCrawlBudget)
