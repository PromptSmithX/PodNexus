import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, PlainSerializer, field_validator

from app.schemas.enums import (
    Coverage,
    DataOrigin,
    DownloadStatus,
    EvidenceMethod,
    ExtractionStatus,
    ImageRole,
    Material,
    ProductType,
    RatingScope,
    Shape,
)

DecimalString = Annotated[Decimal, PlainSerializer(str, return_type=str, when_used="json")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    @field_validator("*", mode="after")
    @classmethod
    def utc_timestamps(cls, value: object) -> object:
        if isinstance(value, datetime):
            if value.tzinfo is None:
                raise ValueError("timestamp must include timezone")
            return value.astimezone(UTC)
        return value


class MarketContext(Contract):
    country: str | None = None
    locale: str | None = None
    currency: str | None = None
    variant: str | None = None

    def context_key(self) -> str:
        return context_key(self)


def context_key(context: MarketContext) -> str:
    """Ordered JSON avoids delimiter collisions; missing components are explicit unknown."""
    return json.dumps(
        [
            context.country.upper() if context.country else "unknown",
            context.locale.replace("_", "-").lower() if context.locale else "unknown",
            context.currency.upper() if context.currency else "unknown",
            context.variant if context.variant else "unknown",
        ],
        ensure_ascii=True,
        separators=(",", ":"),
    )


class SalesSignal(Contract):
    type: str
    raw_text: str
    lower_bound: int | None = None
    exact_count: int | None = None
    period_days: int | None = None
    scope: str = "unknown"
    verification: str = "source_displayed_claim"
    evidence_id: UUID | None = None


class MarketSignals(Contract):
    price: DecimalString | None = None
    compare_at_price: DecimalString | None = None
    currency: str | None = None
    available: bool | None = None
    rating_value: DecimalString | None = None
    review_count: int | None = None
    rating_count: int | None = None
    rating_scope: RatingScope = RatingScope.UNKNOWN
    badges: list[str] = Field(default_factory=list)
    sales_signals: list[SalesSignal] = Field(default_factory=list)
    captured_at: datetime | None = None
    market_context: MarketContext = Field(default_factory=MarketContext)
    crawl_run_id: UUID | None = None
    evidence_ids: list[UUID] = Field(default_factory=list)


class FieldEvidence(Contract):
    evidence_ids: list[UUID] = Field(default_factory=list)
    observation: Literal["observed", "inferred"]
    confidence: float | None = Field(None, ge=0, le=1)
    raw_value: JsonValue = None


class SizeVariant(Contract):
    label_raw: str
    unit_raw: str | None = None
    value_raw: str | None = None
    width_mm: DecimalString | None = None
    height_mm: DecimalString | None = None
    diameter_mm: DecimalString | None = None
    thickness_mm: DecimalString | None = None
    evidence_ids: list[UUID] = Field(default_factory=list)


class PhysicalSpec(Contract):
    product_type: ProductType | None = None
    material: Material | None = None
    shape: Shape | None = None
    shape_mode: Literal["fixed", "custom", "unknown"] = "unknown"
    width_mm: DecimalString | None = None
    height_mm: DecimalString | None = None
    diameter_mm: DecimalString | None = None
    thickness_mm: DecimalString | None = None
    size_variants: list[SizeVariant] = Field(default_factory=list)
    print_technology: str | None = None
    print_sides: int | None = None
    has_hanging_hole: bool | None = None
    is_faux_3d: bool | None = None
    description_raw: str | None = None
    specification_raw: str | None = None
    field_evidence: dict[str, FieldEvidence] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class ImageMeta(Contract):
    id: UUID | None = None
    product_id: UUID | None = None
    source_url: str
    position: int | None = None
    alt_text: str | None = None
    width: int | None = None
    height: int | None = None
    mime_type: str | None = None
    byte_size: int | None = None
    sha256: str | None = None
    phash: str | None = None
    storage_key: str | None = None
    thumbnail_ref: str | None = None
    image_role: ImageRole = ImageRole.UNKNOWN
    download_status: DownloadStatus = DownloadStatus.NOT_ATTEMPTED
    captured_at: datetime | None = None
    evidence_id: UUID | None = None


class PersonalizationOption(Contract):
    value_raw: JsonValue
    label_raw: str | None = None
    position: int | None = None
    thumbnail_ref: str | None = None
    selected: bool | None = None
    evidence_id: UUID | None = None
    option_key: str | None = None
    image_url: str | None = None
    color_hex: str | None = None
    is_default: bool = False


class PersonalizationField(Contract):
    field_id: str | None = None
    key: str
    label_raw: str | None = None
    type: str
    parent_group: str | None = None
    index: int | None = None
    required: bool | None = None
    options: list[PersonalizationOption | str | int] | None = None
    options_status: Literal["not_observed", "partial", "complete"] = "not_observed"
    default_value: JsonValue = None
    repeat_by: str | None = None
    visible_when: JsonValue = None
    constraints: dict[str, JsonValue] = Field(default_factory=dict)
    max_length: int | None = None
    observed_in_path: str | None = None
    evidence_ids: list[UUID] = Field(default_factory=list)
    parent_field_key: str | None = None
    parent_option_key: str | None = None
    is_repeatable: bool = False
    repeat_min: int | None = None
    repeat_max: int | None = None
    repeat_by_key: str | None = None
    placeholder: str | None = None


class PersonalizationSchema(Contract):
    schema_version: Literal[1] = 1
    has_personalization: bool | None = None
    has_live_preview: bool | None = None
    coverage: Coverage = Coverage.NOT_ATTEMPTED
    fields: list[PersonalizationField] = Field(default_factory=list)
    observed_paths: list[str] = Field(default_factory=list)
    unexplored_paths: list[str] = Field(default_factory=list)
    evidence_ids: list[UUID] = Field(default_factory=list)
    has_photo_upload: bool = False
    is_prompt_eligible: bool = True
    personalization_kind: Literal[
        "choices_and_text", "text_only", "choices_only", "photo_upload", "none"
    ] = "none"


class EvidenceItem(Contract):
    id: UUID
    source_id: UUID
    product_id: UUID | None = None
    crawl_run_id: UUID
    url: str
    captured_at: datetime
    method: EvidenceMethod
    field_path: str | None = None
    selector_or_json_path: str | None = None
    raw_excerpt: str | None = Field(None, max_length=2000)
    raw_document_id: UUID | None = None
    parser_version: str
    data_origin: DataOrigin


class PersonalizationResult(PersonalizationSchema):
    """Adapter-level transport carrying evidence items and capture timestamp outside the API schema."""

    evidence: list[EvidenceItem] = Field(default_factory=list, exclude=True)
    captured_at: datetime | None = Field(None, exclude=True)
    product_tags: list[str] = Field(default_factory=list, exclude=True)


class ExtractedVariant(Contract):
    external_variant_id: str | None = None
    variant_key: str
    title: str | None = None
    sku: str | None = None
    size: str | None = None
    options: dict[str, JsonValue] = Field(default_factory=dict)
    price: DecimalString | None = None
    compare_at_price: DecimalString | None = None
    currency: str | None = None
    available: bool | None = None
    is_best_seller: bool = False
    evidence_ids: list[UUID] = Field(default_factory=list)


class FieldDiagnostic(Contract):
    field: str
    code: str
    message: str
    selector_or_json_path: str | None = None


class DiscoveredProduct(Contract):
    source_url: str
    canonical_url: str | None = None
    external_product_id: str | None = None
    title: str | None = None
    thumbnail_url: str | None = None
    price: DecimalString | None = None
    currency: str | None = None
    collection_url: str | None = None
    collection_id: UUID | None = None
    position: int | None = None
    page: int | None = None
    cursor: str | None = None
    sort_order: str | None = None
    badges: list[str] = Field(default_factory=list)
    captured_at: datetime | None = None
    market_context: MarketContext = Field(default_factory=MarketContext)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    data_origin: DataOrigin


class DiscoveryPage(Contract):
    collection_url: str
    products: list[DiscoveredProduct]
    next_cursor: str | None = None
    collection_urls: list[str] = Field(default_factory=list)
    diagnostics: list[FieldDiagnostic] = Field(default_factory=list)
    parser_version: str
    selector_version: str
    data_origin: DataOrigin


class ExtractedProduct(Contract):
    source_url: str
    canonical_url: str
    external_product_id: str | None = None
    handle: str | None = None
    title: str | None = None
    description_text: str | None = None
    description_raw: str | None = None
    description_raw_ref: str | None = None
    vendor: str | None = None
    source_product_type: str | None = None
    tags: list[str] | None = None
    product_tags: list[str] = Field(default_factory=list)
    thumbnail_url: str | None = None
    published_at: datetime | None = None
    market_context: MarketContext = Field(default_factory=MarketContext)
    variants: list[ExtractedVariant] = Field(default_factory=list)
    images: list[ImageMeta] = Field(default_factory=list)
    market_signals: MarketSignals | None = None
    physical_spec: PhysicalSpec | None = None
    personalization: PersonalizationSchema | None = None
    has_personalization: bool | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)
    diagnostics: list[FieldDiagnostic] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    extraction_status: ExtractionStatus = ExtractionStatus.PARTIAL
    data_origin: DataOrigin
    parser_version: str
    selector_version: str


class DeepCrawlBudget(Contract):
    max_depth: int = Field(3, ge=0, le=10)
    max_interactions: int = Field(15, ge=0, le=100)
    max_branches: int = Field(10, ge=0, le=100)
    timeout_seconds: float = Field(60, gt=0, le=300)


class ExportSource(Contract):
    domain: str
    url: str
    data_origin: DataOrigin


class ExportCollection(Contract):
    id: UUID
    title: str | None = None
    canonical_url: str


class ExportQuality(Contract):
    status: ExtractionStatus
    missing_fields: list[str]


class ResearchExport(Contract):
    schema_version: Literal["1.0"] = "1.0"
    product_id: UUID
    source: ExportSource
    title: str | None
    description_text: str | None
    collections: list[ExportCollection]
    market_snapshot: MarketSignals | None
    physical_spec: PhysicalSpec | None
    images: list[ImageMeta]
    personalization: PersonalizationSchema | None
    ai_analysis: None = None
    supplier_matches: list[JsonValue] = Field(default_factory=list, max_length=0)
    quality: ExportQuality
    evidence_refs: list[UUID]
