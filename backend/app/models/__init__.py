"""Relational persistence contract; all timestamps are timezone aware UTC."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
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
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.schemas.enums import (
    AccessStatus,
    AnalysisStatus,
    Availability,
    CostStatus,
    Coverage,
    DataOrigin,
    DownloadStatus,
    EvidenceMethod,
    ExtractionStatus,
    IdeaPipelineStatus,
    IdeaReviewDecision,
    IdeaReviewStatus,
    ImageRole,
    ImportStatus,
    JobState,
    JobType,
    MatchReviewStatus,
    MatchStatus,
    OpportunityStatus,
    ProviderProfile,
    RatingScope,
    ReservationStatus,
    RunState,
    SourcingStatus,
    StageName,
    StageState,
    SupplierApproval,
    TemplateStatus,
    VisualRole,
    WorkflowMode,
    WorkflowStatus,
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
        CheckConstraint(
            "status IN ('queued','submitting','running','succeeded','failed','ambiguous','canceled')",
            name="ck_image_status",
        ),
        Index("ix_image_queue", "status", "available_at"),
    )
    provider: Mapped[str] = mapped_column(Text, default="muse", server_default="muse")
    model: Mapped[str | None] = mapped_column(Text)
    request_hash: Mapped[str | None] = mapped_column(CHAR(64))
    data_origin: Mapped[DataOrigin | None] = mapped_column(enum_type(DataOrigin))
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


class FaceTemplate(Entity, Base):
    __tablename__ = "face_templates"
    __table_args__ = (
        CheckConstraint(
            "status IN ('planning','drawing','mockup','ready','failed')",
            name="ck_face_template_status",
        ),
        CheckConstraint(
            "mockup_status IN ('none','ready','failed')",
            name="ck_face_template_mockup_status",
        ),
        Index("ix_face_template_queue", "status", "available_at"),
    )
    product_id: Mapped[UUID] = mapped_column(
        ForeignKey("market_products.id", ondelete="CASCADE"), unique=True, index=True
    )
    status: Mapped[str] = mapped_column(Text, default="planning", server_default="planning")
    source_image_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    redraw_prompt: Mapped[str | None] = mapped_column(Text)
    template_key: Mapped[str | None] = mapped_column(Text)
    canvas: Mapped[dict[str, int] | None] = mapped_column(JSONB)
    options: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default="[]")
    text_fields: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    text_box: Mapped[dict[str, int] | None] = mapped_column(JSONB)
    font: Mapped[str | None] = mapped_column(Text)
    text_color_hex: Mapped[str | None] = mapped_column(Text)
    mockup_photo_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("product_images.id", ondelete="SET NULL")
    )
    mockup_spec: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    mockup_files: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    mockup_status: Mapped[str] = mapped_column(Text, default="none", server_default="none")
    template_generation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("image_generations.id", ondelete="SET NULL")
    )
    blank_generation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("image_generations.id", ondelete="SET NULL")
    )
    error: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    lease_owner: Mapped[str | None] = mapped_column(Text)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FaceSwap(Entity, Base):
    __tablename__ = "face_swaps"
    __table_args__ = (
        CheckConstraint(
            "status IN ('prompting','generating','finishing','succeeded','failed')",
            name="ck_face_swap_status",
        ),
        Index("ix_face_swap_queue", "status", "available_at"),
    )
    product_id: Mapped[UUID] = mapped_column(
        ForeignKey("market_products.id", ondelete="CASCADE"), index=True
    )
    product_image_id: Mapped[UUID] = mapped_column(
        ForeignKey("product_images.id", ondelete="CASCADE"), index=True
    )
    template_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("face_templates.id", ondelete="SET NULL"), index=True
    )
    reference_key: Mapped[str | None] = mapped_column(Text)
    face_key: Mapped[str] = mapped_column(Text)
    face_mime: Mapped[str] = mapped_column(Text)
    options: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    name_text: Mapped[str | None] = mapped_column(Text)
    gemini_prompt: Mapped[str | None] = mapped_column(Text)
    target_note: Mapped[str | None] = mapped_column(Text)
    image_generation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("image_generations.id", ondelete="SET NULL"), index=True
    )
    separation_generation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("image_generations.id", ondelete="SET NULL")
    )
    print_key: Mapped[str | None] = mapped_column(Text)
    white_key: Mapped[str | None] = mapped_column(Text)
    mockup_key: Mapped[str | None] = mapped_column(Text)
    print_meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, default="prompting", server_default="prompting")
    error: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    muse_resends: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    lease_owner: Mapped[str | None] = mapped_column(Text)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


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
    thumbnail_url: Mapped[str | None] = mapped_column(Text)
    product_tags: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    personalization_kind: Mapped[str] = mapped_column(Text, default="none", server_default="none")
    has_photo_upload: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_prompt_eligible: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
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
    is_best_seller: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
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


class PersonalizationField(Entity, Base):
    __tablename__ = "personalization_fields"
    __table_args__ = (UniqueConstraint("product_id", "field_key"),)
    product_id: Mapped[UUID] = mapped_column(
        ForeignKey("market_products.id", ondelete="CASCADE"), index=True
    )
    field_key: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    field_type: Mapped[str] = mapped_column(Text)
    parent_option_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "personalization_options.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_personalization_field_parent_option",
        )
    )
    is_repeatable: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    repeat_min: Mapped[int | None] = mapped_column(Integer)
    repeat_max: Mapped[int | None] = mapped_column(Integer)
    repeat_by_field_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("personalization_fields.id", ondelete="SET NULL")
    )
    required: Mapped[bool | None] = mapped_column(Boolean)
    max_length: Mapped[int | None] = mapped_column(Integer)
    default_value: Mapped[str | None] = mapped_column(Text)
    placeholder: Mapped[str | None] = mapped_column(Text)
    display_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class PersonalizationOption(Entity, Base):
    __tablename__ = "personalization_options"
    __table_args__ = (UniqueConstraint("field_id", "option_key"),)
    field_id: Mapped[UUID] = mapped_column(
        ForeignKey("personalization_fields.id", ondelete="CASCADE"), index=True
    )
    option_key: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(Text)
    color_hex: Mapped[str | None] = mapped_column(Text)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    display_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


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


class AnalysisInputManifest(Entity, Base):
    __tablename__ = "analysis_input_manifests"
    __table_args__ = (
        UniqueConstraint("input_hash", "policy_version"),
        Index("ix_analysis_input_manifests_product_id_created_at", "product_id", "created_at"),
    )
    product_id: Mapped[UUID] = mapped_column(ForeignKey("market_products.id"))
    snapshot_id: Mapped[UUID | None] = mapped_column(ForeignKey("product_snapshots.id"))
    personalization_config_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("personalization_configs.id")
    )
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    policy_version: Mapped[str] = mapped_column(Text)
    input_hash: Mapped[str] = mapped_column(CHAR(64))
    manifest: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MarketOpportunityScore(Entity, Base):
    __tablename__ = "market_opportunity_scores"
    __table_args__ = (UniqueConstraint("manifest_id", "scoring_version"),)
    manifest_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_input_manifests.id"))
    scoring_version: Mapped[str] = mapped_column(Text)
    status: Mapped[OpportunityStatus] = mapped_column(enum_type(OpportunityStatus))
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 4))
    coverage: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    components: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProductAnalysis(Entity, Base):
    __tablename__ = "product_analyses"
    manifest_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_input_manifests.id"))
    cache_key: Mapped[str] = mapped_column(Text, unique=True)
    provider: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(Text)
    schema_version: Mapped[str] = mapped_column(Text)
    status: Mapped[AnalysisStatus] = mapped_column(enum_type(AnalysisStatus))
    result: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB)
    error: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB)
    usage: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    cost_status: Mapped[CostStatus] = mapped_column(enum_type(CostStatus))
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Supplier(Entity, Base):
    __tablename__ = "suppliers"
    connector: Mapped[str | None] = mapped_column(Text)
    connector_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    approval_status: Mapped[SupplierApproval] = mapped_column(enum_type(SupplierApproval))
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    source_ref: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupplierImport(Entity, Base):
    __tablename__ = "supplier_imports"
    __table_args__ = (
        CheckConstraint("format IN ('csv', 'json')", name="ck_supplier_imports_format"),
    )
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("suppliers.id"))
    status: Mapped[ImportStatus] = mapped_column(enum_type(ImportStatus))
    format: Mapped[str] = mapped_column(Text)
    file_hash: Mapped[str] = mapped_column(CHAR(64))
    row_count: Mapped[int] = mapped_column(Integer)
    report: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    normalized_rows: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    actor: Mapped[str] = mapped_column(Text)
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SupplierBlank(Entity, Base):
    __tablename__ = "supplier_blanks"
    __table_args__ = (UniqueConstraint("supplier_id", "sku", "variant_key"),)
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("suppliers.id"))
    sku: Mapped[str] = mapped_column(Text)
    variant_key: Mapped[str] = mapped_column(Text)
    current_revision_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "blank_revisions.id", name="fk_supplier_blanks_current_revision_id", use_alter=True
        )
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BlankRevision(Entity, Base):
    __tablename__ = "blank_revisions"
    external_ids: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    geometry_status: Mapped[str] = mapped_column(Text, default="unknown", server_default="unknown")
    product_url: Mapped[str | None] = mapped_column(Text)
    url_kind: Mapped[str] = mapped_column(Text, default="unknown", server_default="unknown")
    url_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    url_evidence: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    __table_args__ = (
        CheckConstraint(
            "geometry_status IN ('verified','partial','unknown')", name="ck_blank_geometry_status"
        ),
        CheckConstraint(
            "url_kind IN ('product_detail','catalog_fallback','candidate_unverified','unknown')",
            name="ck_blank_url_kind",
        ),
        UniqueConstraint("blank_id", "revision"),
        UniqueConstraint("blank_id", "content_hash"),
        Index(
            "ix_blank_revisions_product_type_material_shape_market",
            "product_type",
            "material",
            "shape",
            "market",
        ),
    )
    blank_id: Mapped[UUID] = mapped_column(ForeignKey("supplier_blanks.id"))
    revision: Mapped[int] = mapped_column(Integer)
    spec: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    product_type: Mapped[str | None] = mapped_column(Text)
    material: Mapped[str | None] = mapped_column(Text)
    shape: Mapped[str | None] = mapped_column(Text)
    market: Mapped[str] = mapped_column(Text)
    approval_status: Mapped[SupplierApproval] = mapped_column(enum_type(SupplierApproval))
    availability: Mapped[Availability] = mapped_column(enum_type(Availability))
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    currency: Mapped[str | None] = mapped_column(CHAR(3))
    content_hash: Mapped[str] = mapped_column(CHAR(64))
    import_id: Mapped[UUID | None] = mapped_column(ForeignKey("supplier_imports.id"))
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PrintTemplate(Entity, Base):
    __tablename__ = "print_templates"
    __table_args__ = (UniqueConstraint("blank_revision_id", "region_key"),)
    blank_revision_id: Mapped[UUID] = mapped_column(ForeignKey("blank_revisions.id"))
    region_key: Mapped[str] = mapped_column(Text)
    status: Mapped[TemplateStatus] = mapped_column(enum_type(TemplateStatus))
    geometry: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupplierMatch(Entity, Base):
    __tablename__ = "supplier_matches"
    __table_args__ = (UniqueConstraint("manifest_id", "blank_revision_id", "matcher_version"),)
    manifest_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_input_manifests.id"))
    analysis_id: Mapped[UUID | None] = mapped_column(ForeignKey("product_analyses.id"))
    blank_revision_id: Mapped[UUID] = mapped_column(ForeignKey("blank_revisions.id"))
    matcher_version: Mapped[str] = mapped_column(Text)
    status: Mapped[MatchStatus] = mapped_column(enum_type(MatchStatus))
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 4))
    components: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    comparisons: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    reason_codes: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    review_status: Mapped[MatchReviewStatus] = mapped_column(enum_type(MatchReviewStatus))
    reviewed_by: Mapped[str | None] = mapped_column(Text)
    review_reason: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SourcingRequest(Entity, Base):
    __tablename__ = "sourcing_requests"
    __table_args__ = (UniqueConstraint("manifest_id", "matcher_version"),)
    manifest_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_input_manifests.id"))
    matcher_version: Mapped[str] = mapped_column(Text)
    status: Mapped[SourcingStatus] = mapped_column(enum_type(SourcingStatus))
    reason_codes: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ConceptFamily(Entity, Base):
    __tablename__ = "concept_families"
    __table_args__ = (UniqueConstraint("data_origin", "product_type", "fingerprint"),)
    product_type: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(CHAR(64))
    label: Mapped[str] = mapped_column(Text)
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProductIdea(Entity, Base):
    __tablename__ = "product_ideas"
    __table_args__ = (
        UniqueConstraint("data_origin", "fingerprint"),
        Index(
            "ix_product_ideas_pipeline_status_review_status_created_at",
            "pipeline_status",
            "review_status",
            "created_at",
        ),
    )
    concept_family_id: Mapped[UUID] = mapped_column(ForeignKey("concept_families.id"))
    fingerprint: Mapped[str] = mapped_column(CHAR(64))
    pipeline_status: Mapped[IdeaPipelineStatus] = mapped_column(enum_type(IdeaPipelineStatus))
    review_status: Mapped[IdeaReviewStatus] = mapped_column(
        enum_type(IdeaReviewStatus), default="pending", server_default="pending"
    )
    current_revision_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("idea_revisions.id", name="fk_product_ideas_current_revision_id", use_alter=True)
    )
    workflow_run_id: Mapped[UUID | None] = mapped_column(ForeignKey("workflow_runs.id"))
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 4))
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IdeaRevision(Entity, Base):
    __tablename__ = "idea_revisions"
    __table_args__ = (
        CheckConstraint(
            "validation_status IN ('passed', 'failed', 'needs_review')",
            name="ck_idea_revisions_validation_status",
        ),
        UniqueConstraint("idea_id", "revision"),
        UniqueConstraint("idea_id", "spec_hash"),
    )
    idea_id: Mapped[UUID] = mapped_column(ForeignKey("product_ideas.id"))
    revision: Mapped[int] = mapped_column(Integer)
    parent_revision_id: Mapped[UUID | None] = mapped_column(ForeignKey("idea_revisions.id"))
    spec: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    spec_hash: Mapped[str] = mapped_column(CHAR(64))
    blank_revision_id: Mapped[UUID | None] = mapped_column(ForeignKey("blank_revisions.id"))
    validation_status: Mapped[str] = mapped_column(Text)
    validation: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    provider: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IdeaReference(Base):
    __tablename__ = "idea_references"
    idea_revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("idea_revisions.id"), primary_key=True
    )
    manifest_id: Mapped[UUID] = mapped_column(
        ForeignKey("analysis_input_manifests.id"), primary_key=True
    )
    analysis_id: Mapped[UUID | None] = mapped_column(ForeignKey("product_analyses.id"))
    match_id: Mapped[UUID | None] = mapped_column(ForeignKey("supplier_matches.id"))
    evidence_ids: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)


class IdeaVisual(Entity, Base):
    __tablename__ = "idea_visuals"
    __table_args__ = (
        CheckConstraint(
            "qa_status IN ('pending', 'passed', 'flagged', 'failed')",
            name="ck_idea_visuals_qa_status",
        ),
        UniqueConstraint("idea_revision_id", "role", "image_generation_id"),
    )
    idea_revision_id: Mapped[UUID] = mapped_column(ForeignKey("idea_revisions.id"))
    role: Mapped[VisualRole] = mapped_column(enum_type(VisualRole))
    image_generation_id: Mapped[UUID] = mapped_column(ForeignKey("image_generations.id"))
    qa: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB)
    qa_status: Mapped[str] = mapped_column(Text)
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IdeaReview(Entity, Base):
    __tablename__ = "idea_reviews"
    idea_id: Mapped[UUID] = mapped_column(ForeignKey("product_ideas.id"))
    idea_revision_id: Mapped[UUID] = mapped_column(ForeignKey("idea_revisions.id"))
    actor: Mapped[str] = mapped_column(Text)
    decision: Mapped[IdeaReviewDecision] = mapped_column(enum_type(IdeaReviewDecision))
    reason_code: Mapped[str | None] = mapped_column(Text)
    reason_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WorkflowRun(Entity, Base):
    __tablename__ = "workflow_runs"
    mode: Mapped[WorkflowMode] = mapped_column(enum_type(WorkflowMode))
    provider_profile: Mapped[ProviderProfile] = mapped_column(enum_type(ProviderProfile))
    status: Mapped[WorkflowStatus] = mapped_column(enum_type(WorkflowStatus))
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    params: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    counters: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    schedule_key: Mapped[str | None] = mapped_column(Text, unique=True)
    budget_usd: Mapped[Decimal] = mapped_column(Numeric(12, 4))
    requested_by: Mapped[str] = mapped_column(Text)
    error: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str | None] = mapped_column(Text, unique=True)


class WorkflowStageJob(Entity, Base):
    __tablename__ = "workflow_stage_jobs"
    __table_args__ = (Index("ix_workflow_stage_jobs_state_available_at", "state", "available_at"),)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_runs.id"))
    stage: Mapped[StageName] = mapped_column(enum_type(StageName))
    entity_type: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[UUID | None] = mapped_column(Uuid)
    dedup_key: Mapped[str] = mapped_column(Text, unique=True)
    state: Mapped[StageState] = mapped_column(enum_type(StageState))
    attempt: Mapped[int] = mapped_column(Integer)
    max_attempts: Mapped[int] = mapped_column(Integer)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    lease_owner: Mapped[str | None] = mapped_column(Text)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    input_refs: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    output_refs: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, default=dict)
    last_error: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WorkflowEvent(Entity, Base):
    __tablename__ = "workflow_events"
    __table_args__ = (Index("ix_workflow_events_run_id_created_at", "run_id", "created_at"),)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_runs.id"))
    stage_job_id: Mapped[UUID | None] = mapped_column(ForeignKey("workflow_stage_jobs.id"))
    stage: Mapped[StageName | None] = mapped_column(enum_type(StageName))
    event_type: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[UUID | None] = mapped_column(Uuid)
    reason_code: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    provider: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    usage: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AIUsageEvent(Entity, Base):
    __tablename__ = "ai_usage_events"
    operation: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    workflow_run_id: Mapped[UUID | None] = mapped_column(ForeignKey("workflow_runs.id"))
    stage_job_id: Mapped[UUID | None] = mapped_column(ForeignKey("workflow_stage_jobs.id"))
    entity_id: Mapped[UUID | None] = mapped_column(Uuid)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    images: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    cost_status: Mapped[CostStatus] = mapped_column(enum_type(CostStatus))
    data_origin: Mapped[DataOrigin] = mapped_column(enum_type(DataOrigin))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AIBudgetReservation(Entity, Base):
    __tablename__ = "ai_budget_reservations"
    scope_key: Mapped[str] = mapped_column(Text)
    workflow_run_id: Mapped[UUID | None] = mapped_column(ForeignKey("workflow_runs.id"))
    stage_job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("workflow_stage_jobs.id"), unique=True
    )
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    actual_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    status: Mapped[ReservationStatus] = mapped_column(enum_type(ReservationStatus))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ArtworkEntity(Entity):
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=text("now()")
    )


class SupplierSyncRun(ArtworkEntity, Base):
    __tablename__ = "supplier_sync_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','succeeded','partial','failed','blocked')",
            name="ck_supplier_sync_status",
        ),
        CheckConstraint("trigger IN ('manual','schedule','run')", name="ck_supplier_sync_trigger"),
        Index(
            "uq_supplier_active_sync",
            "supplier_id",
            unique=True,
            postgresql_where=text("status IN ('queued','running')"),
        ),
    )
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("suppliers.id"))
    connector: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="queued")
    trigger: Mapped[str] = mapped_column(Text, default="manual")
    workflow_run_id: Mapped[UUID | None] = mapped_column(ForeignKey("workflow_runs.id"))
    checkpoint: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    counters: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    lease_owner: Mapped[str | None] = mapped_column(Text)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ArtworkPlan(ArtworkEntity, Base):
    __tablename__ = "artwork_plans"
    __table_args__ = (
        UniqueConstraint("idea_revision_id", "plan_hash"),
        UniqueConstraint("idea_revision_id", "revision"),
        CheckConstraint(
            "status IN ('draft','executable','blocked','superseded')", name="ck_artwork_plan_status"
        ),
        CheckConstraint("revision >= 1", name="ck_artwork_plan_revision"),
    )
    idea_revision_id: Mapped[UUID] = mapped_column(ForeignKey("idea_revisions.id"))
    blank_revision_id: Mapped[UUID] = mapped_column(ForeignKey("blank_revisions.id"))
    revision: Mapped[int] = mapped_column(Integer)
    schema_version: Mapped[str] = mapped_column(Text, default="artwork-plan.v1")
    plan: Mapped[dict[str, Any]] = mapped_column(JSONB)
    plan_hash: Mapped[str] = mapped_column(CHAR(64))
    status: Mapped[str] = mapped_column(Text, default="draft")
    blockers: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    workflow_run_id: Mapped[UUID | None] = mapped_column(ForeignKey("workflow_runs.id"))


class ArtworkTask(ArtworkEntity, Base):
    __tablename__ = "artwork_tasks"
    __table_args__ = (
        UniqueConstraint("plan_id", "task_key", "revision"),
        Index("ix_artwork_tasks_state_available_at", "state", "available_at"),
        CheckConstraint(
            "state IN ('queued','waiting_dependencies','running','submitted','retry_wait','succeeded','failed','blocked','ambiguous','canceled','skipped')",
            name="ck_artwork_task_state",
        ),
        CheckConstraint(
            "attempt >= 0 AND max_attempts BETWEEN 1 AND 3 AND revision >= 1",
            name="ck_artwork_task_attempt",
        ),
    )
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("artwork_plans.id"))
    task_key: Mapped[str] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    operation: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text)
    layer_id: Mapped[str | None] = mapped_column(Text)
    option_key: Mapped[str | None] = mapped_column(Text)
    depends_on: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB)
    request_hash: Mapped[str] = mapped_column(CHAR(64))
    state: Mapped[str] = mapped_column(Text, default="queued")
    blocked_reason: Mapped[str | None] = mapped_column(Text)
    root_task_key: Mapped[str | None] = mapped_column(Text)
    image_generation_id: Mapped[UUID | None] = mapped_column(ForeignKey("image_generations.id"))
    attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    lease_owner: Mapped[str | None] = mapped_column(Text)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )


class ArtworkTaskAttempt(ArtworkEntity, Base):
    __tablename__ = "artwork_task_attempts"
    __table_args__ = (
        UniqueConstraint("task_id", "attempt"),
        CheckConstraint(
            "state IN ('queued','waiting_dependencies','running','submitted','retry_wait','succeeded','failed','blocked','ambiguous','canceled','skipped')",
            name="ck_artwork_attempt_state",
        ),
        CheckConstraint("attempt >= 1", name="ck_artwork_attempt_number"),
    )
    task_id: Mapped[UUID] = mapped_column(ForeignKey("artwork_tasks.id"))
    attempt: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(Text)
    provider_handle: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    request_hash: Mapped[str] = mapped_column(CHAR(64))
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ArtworkAsset(ArtworkEntity, Base):
    __tablename__ = "artwork_assets"
    __table_args__ = (
        Index("ix_artwork_assets_plan_layer_option", "plan_id", "layer_id", "option_key"),
    )
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("artwork_plans.id"))
    task_id: Mapped[UUID] = mapped_column(ForeignKey("artwork_tasks.id"))
    layer_id: Mapped[str | None] = mapped_column(Text)
    option_key: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    storage_key: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(CHAR(64))
    mime: Mapped[str] = mapped_column(Text)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    mode: Mapped[str | None] = mapped_column(Text)
    has_alpha: Mapped[bool] = mapped_column(Boolean)
    parent_asset_ids: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    provenance: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    rights: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    stale: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))


class ArtworkQARun(ArtworkEntity, Base):
    __tablename__ = "artwork_qa_runs"
    __table_args__ = (
        UniqueConstraint("plan_id", "input_hash", "rules_version"),
        CheckConstraint(
            "overall IN ('pass','warn','fail','unknown')", name="ck_artwork_qa_overall"
        ),
    )
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("artwork_plans.id"))
    input_hash: Mapped[str] = mapped_column(CHAR(64))
    rules_version: Mapped[str] = mapped_column(Text)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB)
    overall: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)


class ArtworkPackage(ArtworkEntity, Base):
    __tablename__ = "artwork_packages"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','package_validated','invalid')", name="ck_artwork_package_status"
        ),
        CheckConstraint(
            "layra_status IN ('waiting_layra_import','layra_imported')",
            name="ck_artwork_package_layra_status",
        ),
        UniqueConstraint("idea_id", "version"),
    )
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("artwork_plans.id"))
    idea_id: Mapped[UUID] = mapped_column(ForeignKey("product_ideas.id"))
    export_key: Mapped[str] = mapped_column(CHAR(64), unique=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, default="draft")
    layra_status: Mapped[str] = mapped_column(Text, default="waiting_layra_import")
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB)
    manifest_sha256: Mapped[str | None] = mapped_column(CHAR(64))
    zip_storage_key: Mapped[str | None] = mapped_column(Text)
    zip_sha256: Mapped[str | None] = mapped_column(CHAR(64))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    validation: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    stale: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))


class LayraReceipt(ArtworkEntity, Base):
    __tablename__ = "layra_receipts"
    package_id: Mapped[UUID] = mapped_column(ForeignKey("artwork_packages.id"))
    package_sha256: Mapped[str] = mapped_column(CHAR(64))
    template_id: Mapped[str] = mapped_column(Text)
    schema_revision: Mapped[str] = mapped_column(Text)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProviderQuotaReservation(ArtworkEntity, Base):
    __tablename__ = "provider_quota_reservations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('reserved','consumed','released','uncertain')",
            name="ck_provider_quota_status",
        ),
        CheckConstraint("units > 0", name="ck_provider_quota_units"),
        Index("ix_provider_quota_scope_provider", "scope_key", "provider"),
    )
    scope_key: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text)
    workflow_run_id: Mapped[UUID | None] = mapped_column(ForeignKey("workflow_runs.id"))
    artwork_task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("artwork_tasks.id"), unique=True
    )
    units: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, default="reserved")


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[dict[str, Any] | list[Any] | str | int | float | bool | None] = mapped_column(
        JSONB, nullable=False
    )
    updated_by: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=text("now()")
    )
