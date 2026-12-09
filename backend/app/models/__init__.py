"""Relational persistence contract; all timestamps are timezone aware UTC."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.schemas.enums import (
    AccessStatus,
    Coverage,
    DataOrigin,
    DownloadStatus,
    EvidenceMethod,
    ExtractionStatus,
    ImageRole,
    JobState,
    JobType,
    RatingScope,
    RunState,
)


def utcnow() -> datetime:
    return datetime.now(UTC)


def enum_type(enum: type[Any]) -> Enum:
    return Enum(
        enum,
        native_enum=False,
        create_constraint=True,
        values_callable=lambda members: [member.value for member in members],
    )


class Base(DeclarativeBase):
    pass


class Entity:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)


class ImageGeneration(Entity, Base):
    __tablename__ = "image_generations"
    __table_args__ = (
        CheckConstraint("repeat BETWEEN 1 AND 4", name="ck_image_repeat"),
        CheckConstraint("mode IN ('text','reference')", name="ck_image_mode"),
        CheckConstraint("status IN ('queued','submitting','running','succeeded','failed','ambiguous','canceled')", name="ck_image_status"),
        Index("ix_image_queue", "status", "available_at"),
    )
    prompt: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(Text)
    reference_key: Mapped[str | None] = mapped_column(Text)
    reference_mime: Mapped[str | None] = mapped_column(Text)
    repeat: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, default="queued")
    idempotency_key: Mapped[str] = mapped_column(Text, unique=True)
    muse_job_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    muse_results: Mapped[dict[str, list[str]]] = mapped_column(JSONB, default=dict)
    poll_deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outputs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    error: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Source-independent jobs share the worker, without fabricating a crawl source/run.
    job_type: Mapped[str] = mapped_column(Text, default="generate_image")
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_owner: Mapped[str | None] = mapped_column(Text)
    attempt: Mapped[int] = mapped_column(Integer, default=0)


class Source(Entity, Base):
    __tablename__ = "sources"
    domain: Mapped[str] = mapped_column(Text, unique=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    access_status: Mapped[AccessStatus] = mapped_column(
        enum_type(AccessStatus), default=AccessStatus.PENDING
    )
    permission_ref: Mapped[str | None] = mapped_column(Text)
    permission_scope: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    approved_by: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rate_limit: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    retention_policy: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SourcePermissionAudit(Entity, Base):
    __tablename__ = "source_permission_audit"
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    changed_by: Mapped[str] = mapped_column(Text)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    previous_policy: Mapped[dict[str, Any]] = mapped_column(JSONB)
    new_policy: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(Text)


class Collection(Entity, Base):
    __tablename__ = "collections"
    __table_args__ = (UniqueConstraint("source_id", "canonical_url"),)
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id"))
    canonical_url: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))


class MarketProduct(Entity, Base):
    __tablename__ = "market_products"
    __table_args__ = (
        UniqueConstraint("source_id", "canonical_url"),
        Index(
            "uq_product_external_id",
            "source_id",
            "external_product_id",
            unique=True,
            postgresql_where=text("external_product_id IS NOT NULL"),
        ),
        Index("ix_product_source_status", "source_id", "extraction_status"),
        Index("ix_product_last_seen", "last_seen_at"),
    )
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id"))
    external_product_id: Mapped[str | None] = mapped_column(Text)
    canonical_url: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    handle: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    description_text: Mapped[str | None] = mapped_column(Text)
    description_raw_ref: Mapped[str | None] = mapped_column(Text)
    vendor: Mapped[str | None] = mapped_column(Text)
    source_product_type: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str] | None] = mapped_column(JSONB)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    extraction_status: Mapped[ExtractionStatus] = mapped_column(
        enum_type(ExtractionStatus), default=ExtractionStatus.DISCOVERED
    )
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    has_personalization: Mapped[bool | None] = mapped_column(Boolean)
    merge_conflict: Mapped[bool] = mapped_column(default=False)
    market_context: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    missing_fields: Mapped[list[str]] = mapped_column(JSONB, default=list)
    field_diagnostics: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    parser_version: Mapped[str | None] = mapped_column(Text)
    selector_version: Mapped[str | None] = mapped_column(Text)


class ProductCollection(Base):
    __tablename__ = "product_collections"
    product_id: Mapped[UUID] = mapped_column(ForeignKey("market_products.id"), primary_key=True)
    collection_id: Mapped[UUID] = mapped_column(ForeignKey("collections.id"), primary_key=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CrawlRun(Entity, Base):
    __tablename__ = "crawl_runs"
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id"))
    levels: Mapped[list[str]] = mapped_column(JSONB)
    trigger: Mapped[str] = mapped_column(String(40), default="manual")
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    mode: Mapped[str] = mapped_column(String(20))
    fixture_set: Mapped[str | None] = mapped_column(Text)
    limits: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    collection_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    status: Mapped[RunState] = mapped_column(enum_type(RunState), default=RunState.QUEUED)
    counters: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    policy_version: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (CheckConstraint("mode IN ('fixture', 'live')", name="ck_run_mode"),)


class CollectionObservation(Entity, Base):
    __tablename__ = "collection_observations"
    __table_args__ = (
        UniqueConstraint(
            "crawl_run_id",
            "collection_id",
            "product_id",
            "page",
            name="uq_observation_run_collection_product_page",
        ),
    )
    product_id: Mapped[UUID] = mapped_column(ForeignKey("market_products.id"), index=True)
    collection_id: Mapped[UUID] = mapped_column(ForeignKey("collections.id"))
    crawl_run_id: Mapped[UUID] = mapped_column(ForeignKey("crawl_runs.id"))
    position: Mapped[int | None] = mapped_column(Integer)
    page: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    cursor: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[str | None] = mapped_column(Text)
    context_key: Mapped[str] = mapped_column(Text)
    market_context: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    badges: Mapped[list[str]] = mapped_column(JSONB, default=list)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProductVariant(Entity, Base):
    __tablename__ = "product_variants"
    __table_args__ = (UniqueConstraint("product_id", "variant_key"),)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("market_products.id"))
    external_variant_id: Mapped[str | None] = mapped_column(Text)
    variant_key: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    sku: Mapped[str | None] = mapped_column(Text)
    size: Mapped[str | None] = mapped_column(Text)
    options: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    compare_at_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    currency: Mapped[str | None] = mapped_column(String(3))
    available: Mapped[bool | None] = mapped_column(Boolean)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)


class ProductSnapshot(Entity, Base):
    __tablename__ = "product_snapshots"
    __table_args__ = (
        UniqueConstraint("product_id", "crawl_run_id", "context_key"),
        Index("ix_snapshot_product_captured", "product_id", text("captured_at DESC")),
    )
    product_id: Mapped[UUID] = mapped_column(ForeignKey("market_products.id"))
    crawl_run_id: Mapped[UUID] = mapped_column(ForeignKey("crawl_runs.id"))
    context_key: Mapped[str] = mapped_column(Text)
    market_context: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    compare_at_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    currency: Mapped[str | None] = mapped_column(String(3))
    available: Mapped[bool | None] = mapped_column(Boolean)
    rating_value: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    review_count: Mapped[int | None] = mapped_column(Integer)
    rating_count: Mapped[int | None] = mapped_column(Integer)
    rating_scope: Mapped[RatingScope] = mapped_column(
        enum_type(RatingScope), default=RatingScope.UNKNOWN
    )
    badges: Mapped[list[str]] = mapped_column(JSONB, default=list)
    sales_signals: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProductSpec(Entity, Base):
    __tablename__ = "product_specs"
    __table_args__ = (Index("ix_specs_type_material_shape", "product_type", "material", "shape"),)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("market_products.id"), unique=True)
    product_type: Mapped[str | None] = mapped_column(Text)
    material: Mapped[str | None] = mapped_column(Text)
    shape: Mapped[str | None] = mapped_column(Text)
    shape_mode: Mapped[str] = mapped_column(String(20), default="unknown")
    width_mm: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    height_mm: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    diameter_mm: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    thickness_mm: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    size_variants: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    print_technology: Mapped[str | None] = mapped_column(Text)
    print_sides: Mapped[int | None] = mapped_column(Integer)
    has_hanging_hole: Mapped[bool | None] = mapped_column(Boolean)
    is_faux_3d: Mapped[bool | None] = mapped_column(Boolean)
    description_raw: Mapped[str | None] = mapped_column(Text)
    specification_raw: Mapped[str | None] = mapped_column(Text)
    field_evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    warnings: Mapped[list[str]] = mapped_column(JSONB, default=list)
    parser_version: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class RawDocument(Entity, Base):
    __tablename__ = "raw_documents"
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id"))
    crawl_run_id: Mapped[UUID] = mapped_column(ForeignKey("crawl_runs.id"))
    url: Mapped[str] = mapped_column(Text)
    document_type: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(Text)
    http_status: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(Text)
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retention_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class SourceEvidence(Entity, Base):
    __tablename__ = "source_evidence"
    __table_args__ = (Index("ix_evidence_product_field", "product_id", "field_path"),)
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id"))
    product_id: Mapped[UUID | None] = mapped_column(ForeignKey("market_products.id"), index=True)
    crawl_run_id: Mapped[UUID] = mapped_column(ForeignKey("crawl_runs.id"))
    raw_document_id: Mapped[UUID | None] = mapped_column(ForeignKey("raw_documents.id"))
    url: Mapped[str] = mapped_column(Text)
    method: Mapped[EvidenceMethod] = mapped_column(enum_type(EvidenceMethod))
    field_path: Mapped[str | None] = mapped_column(Text)
    selector_or_json_path: Mapped[str | None] = mapped_column(Text)
    raw_excerpt: Mapped[str | None] = mapped_column(String(2000))
    parser_version: Mapped[str] = mapped_column(Text)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))


class ProductImage(Entity, Base):
    __tablename__ = "product_images"
    __table_args__ = (
        UniqueConstraint("product_id", "source_url"),
        Index("ix_images_sha256", "sha256"),
    )
    product_id: Mapped[UUID] = mapped_column(ForeignKey("market_products.id"))
    source_url: Mapped[str] = mapped_column(Text)
    position: Mapped[int | None] = mapped_column(Integer)
    alt_text: Mapped[str | None] = mapped_column(Text)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    mime_type: Mapped[str | None] = mapped_column(Text)
    byte_size: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64))
    phash: Mapped[str | None] = mapped_column(Text)
    storage_key: Mapped[str | None] = mapped_column(Text)
    thumbnail_ref: Mapped[str | None] = mapped_column(Text)
    image_role: Mapped[ImageRole] = mapped_column(enum_type(ImageRole), default=ImageRole.UNKNOWN)
    download_status: Mapped[DownloadStatus] = mapped_column(
        enum_type(DownloadStatus), default=DownloadStatus.NOT_ATTEMPTED
    )
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    evidence_id: Mapped[UUID | None] = mapped_column(ForeignKey("source_evidence.id"))
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)


class PersonalizationConfig(Entity, Base):
    __tablename__ = "personalization_configs"
    __table_args__ = (UniqueConstraint("product_id", "version"),)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("market_products.id"))
    version: Mapped[int] = mapped_column(Integer)
    schema: Mapped[dict[str, Any]] = mapped_column(JSONB)
    coverage: Mapped[Coverage] = mapped_column(enum_type(Coverage), default=Coverage.NOT_ATTEMPTED)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    content_hash: Mapped[str] = mapped_column(String(64))


class CrawlJob(Entity, Base):
    __tablename__ = "crawl_jobs"
    __table_args__ = (
        Index("ix_jobs_state_available_priority", "state", "available_at", "priority"),
        CheckConstraint("attempt >= 0 AND max_attempts > 0", name="ck_job_attempts"),
    )
    run_id: Mapped[UUID] = mapped_column(ForeignKey("crawl_runs.id"), index=True)
    job_type: Mapped[JobType] = mapped_column(enum_type(JobType))
    target_url: Mapped[str] = mapped_column(Text)
    dedup_key: Mapped[str] = mapped_column(Text, unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    state: Mapped[JobState] = mapped_column(enum_type(JobState), default=JobState.QUEUED)
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_owner: Mapped[str | None] = mapped_column(Text)
    last_error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
