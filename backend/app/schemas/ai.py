"""Provider transport and public Phase 2 API DTOs; secrets never belong here."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue

from app.schemas.creative import (
    DesignerBriefV1,
    IdeaTargetV1,
    ProductIdeaSpecV1,
    ValidationReportV1,
)
from app.schemas.enums import (
    AnalysisStatus,
    Availability,
    CostStatus,
    DataOrigin,
    IdeaPipelineStatus,
    IdeaReviewDecision,
    IdeaReviewStatus,
    ImportStatus,
    MatchReviewStatus,
    MatchStatus,
    ProviderProfile,
    SourcingStatus,
    StageName,
    SupplierApproval,
    TemplateStatus,
    VisualRole,
    WorkflowMode,
    WorkflowStatus,
)
from app.schemas.extraction import Contract, DecimalString, ImageMeta, SalesSignal
from app.schemas.intelligence import AnalysisInputManifestV1, OpportunityScoreV1, ProductAnalysisV1
from app.schemas.suppliers import BlankRevisionV1, MatchResultV1, PrintTemplateV1
from app.schemas.workflow import DevelopmentRunCreate, RunCountersV2


class ProviderImage(Contract):
    data: bytes = Field(exclude=True)
    mime: Literal["image/png", "image/jpeg", "image/webp"]


class StructuredRequest(Contract):
    system_instruction: str
    untrusted_data_blocks: list[str]
    response_json_schema: dict[str, JsonValue]
    max_output_tokens: int = Field(ge=1)
    images: list[ProviderImage] = Field(default_factory=list, max_length=12)


class VisionRequest(StructuredRequest):
    images: list[ProviderImage] = Field(max_length=12)


class ProviderUsage(Contract):
    input_tokens: int | None = Field(None, ge=0)
    output_tokens: int | None = Field(None, ge=0)


class StructuredResult(Contract):
    parsed_json: dict[str, JsonValue]
    raw_text: str
    usage: ProviderUsage
    provider: str
    model: str | None
    latency_ms: int = Field(ge=0)
    finish_reason: str | None


class ProviderCapabilities(Contract):
    references: bool
    aspect_ratio: bool
    size: bool
    transparent_background: bool
    structured_json: bool
    idempotency: bool
    usage: bool
    supported_inputs: list[str]


class ImageRequest(Contract):
    prompt: str
    repeat: int = Field(1, ge=1, le=4)
    reference: ProviderImage | None = None
    idempotency_key: str


class ProviderHandle(Contract):
    job_ids: list[str]


class ProviderOutput(Contract):
    asset_id: str


class GenerationState(Contract):
    status: str
    outputs: list[ProviderOutput]


class VerifiedImage(Contract):
    data: bytes = Field(exclude=True)
    mime: str


class OpportunityMatchSummary(Contract):
    best_status: MatchStatus | None
    eligible_count: int = Field(ge=0)
    sourcing_required: bool


class OpportunityListItem(Contract):
    id: UUID
    product_id: UUID
    data_origin: DataOrigin
    score: OpportunityScoreV1 | None
    created_at: datetime
    title: str | None
    source_id: UUID
    source_domain: str
    source_url: str
    hero_image: ImageMeta | None
    product_type: str | None
    material: str | None
    shape: str | None
    latest_price: DecimalString | None
    currency: str | None
    review_count: int | None
    rating_scope: str | None
    merchant_claims: list[SalesSignal]
    analysis_status: AnalysisStatus | None
    match_summary: OpportunityMatchSummary


class OpportunityDetail(OpportunityListItem):
    manifest: AnalysisInputManifestV1
    latest_analysis: AnalysisItem | None
    matches: list[MatchItem]
    related_idea_ids: list[UUID]


class AnalysisCreate(Contract):
    provider_profile: ProviderProfile = ProviderProfile.MOCK
    policy_version: str = "manifest.v1"


class AnalysisItem(Contract):
    id: UUID
    manifest_id: UUID
    status: AnalysisStatus
    provider: str
    model: str | None
    result: ProductAnalysisV1 | None
    error: dict[str, JsonValue] | None
    cost_usd: DecimalString | None
    cost_status: CostStatus
    data_origin: DataOrigin
    created_at: datetime


class MatchCreate(Contract):
    analysis_id: UUID | None = None


class MatchItem(Contract):
    id: UUID
    manifest_id: UUID
    analysis_id: UUID | None
    blank_revision_id: UUID
    matcher_version: str
    result: MatchResultV1
    review_status: MatchReviewStatus
    data_origin: DataOrigin
    created_at: datetime


class SupplierCreate(Contract):
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    approval_status: SupplierApproval = SupplierApproval.CANDIDATE
    data_origin: DataOrigin
    source_ref: str | None = None
    notes: str | None = None


class SupplierItem(SupplierCreate):
    last_sync_at: datetime | None = None
    stale: bool | None = None
    id: UUID
    created_at: datetime
    updated_at: datetime


class TemplateReadinessV1(Contract):
    region_key: str
    status: TemplateStatus


class BlankItem(Contract):
    geometry_status: Literal["verified", "partial", "unknown"] = "unknown"
    url_kind: Literal["product_detail", "catalog_fallback", "candidate_unverified", "unknown"] = (
        "unknown"
    )
    product_url: str | None = None
    url_verified_at: datetime | None = None
    external_ids: dict[str, JsonValue] = Field(default_factory=dict)
    id: UUID
    supplier_id: UUID
    sku: str
    variant_key: str
    current_revision_id: UUID | None
    supplier_code: str
    revision: int | None
    approval_status: SupplierApproval
    availability: Availability
    template_readiness: list[TemplateReadinessV1]
    spec: BlankRevisionV1 | None
    data_origin: DataOrigin
    created_at: datetime


class BlankRevisionItem(Contract):
    geometry_status: Literal["verified", "partial", "unknown"] = "unknown"
    url_kind: Literal["product_detail", "catalog_fallback", "candidate_unverified", "unknown"] = (
        "unknown"
    )
    product_url: str | None = None
    url_verified_at: datetime | None = None
    external_ids: dict[str, JsonValue] = Field(default_factory=dict)
    id: UUID
    revision: int
    spec: BlankRevisionV1
    content_hash: str
    import_id: UUID | None
    effective_at: datetime
    created_at: datetime
    templates: list[PrintTemplateV1]


class BlankDetail(BlankItem):
    revisions: list[BlankRevisionItem]


class ImportPreview(Contract):
    id: UUID
    supplier_id: UUID
    status: ImportStatus
    row_count: int
    report: dict[str, JsonValue]
    data_origin: DataOrigin
    created_at: datetime


class ImportCommit(Contract):
    confirm: bool


class MatchReview(Contract):
    review_status: MatchReviewStatus
    reason: str = Field(min_length=1)


class SourcingRequestItem(Contract):
    id: UUID
    manifest_id: UUID
    status: SourcingStatus
    matcher_version: str
    reason_codes: list[str]
    data_origin: DataOrigin
    created_at: datetime
    resolved_at: datetime | None


class IdeaBlankSummary(Contract):
    blank_revision_id: UUID
    supplier_code: str
    sku: str
    product_type: str | None
    material: str | None
    shape: str | None


class IdeaPersonalizationSummary(Contract):
    field_count: int
    repeatable: bool
    max_repeat: int | None


class IdeaConceptVisual(Contract):
    image_generation_id: UUID
    output_index: int | None
    role: VisualRole
    status: str


class IdeaMarketReference(Contract):
    manifest_id: UUID
    product_id: UUID
    title: str | None
    source_url: str
    analysis_id: UUID | None
    match_id: UUID | None
    evidence_ids: list[UUID]


class IdeaListItem(Contract):
    title_en: str | None = None
    summary_vi: str | None = None
    target: IdeaTargetV1 | None = None
    blank_summary: IdeaBlankSummary | None = None
    personalization_summary: IdeaPersonalizationSummary | None = None
    complexity: str | None = None
    qa_status: Literal["pending", "passed", "flagged", "failed"] | None = None
    match_status: MatchStatus | None = None
    concept_visual: IdeaConceptVisual | None = None
    id: UUID
    concept_family_id: UUID
    pipeline_status: IdeaPipelineStatus
    review_status: IdeaReviewStatus
    current_revision_id: UUID | None
    score: DecimalString | None
    data_origin: DataOrigin
    created_at: datetime
    updated_at: datetime


class IdeaRevisionCreate(Contract):
    parent_revision_id: UUID
    spec: ProductIdeaSpecV1


class IdeaRevisionItem(Contract):
    id: UUID
    idea_id: UUID
    revision: int
    parent_revision_id: UUID | None
    spec: ProductIdeaSpecV1
    validation: ValidationReportV1
    created_at: datetime


class IdeaReviewCreate(Contract):
    idea_revision_id: UUID
    expected_revision_id: UUID | None = None
    decision: IdeaReviewDecision
    reason_code: str | None = None
    reason_text: str | None = None


class IdeaReviewItem(IdeaReviewCreate):
    id: UUID
    idea_id: UUID
    actor: str
    created_at: datetime


class IdeaVisualCreate(Contract):
    idea_revision_id: UUID
    roles: list[VisualRole] = Field(min_length=1, max_length=2)


class IdeaVisualItem(Contract):
    id: UUID
    idea_revision_id: UUID
    image_generation_id: UUID
    role: VisualRole
    qa_status: Literal["pending", "passed", "flagged", "failed"]
    data_origin: DataOrigin
    created_at: datetime


class IdeaDetail(IdeaListItem):
    revisions: list[IdeaRevisionItem]
    evidence_refs: list[UUID] = Field(default_factory=list)
    blank: BlankItem | None = None
    visuals: list[IdeaVisualItem] = Field(default_factory=list)
    validation: ValidationReportV1 | None = None
    reviews: list[IdeaReviewItem] = Field(default_factory=list)
    market_references: list[IdeaMarketReference] = Field(default_factory=list)


class DevelopmentRunItem(Contract):
    id: UUID
    mode: WorkflowMode
    provider_profile: ProviderProfile
    status: WorkflowStatus
    data_origin: DataOrigin
    counters: RunCountersV2
    budget_usd: DecimalString
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class StageStateCounts(Contract):
    queued: int = Field(0, ge=0)
    running: int = Field(0, ge=0)
    retry_wait: int = Field(0, ge=0)
    succeeded: int = Field(0, ge=0)
    skipped: int = Field(0, ge=0)
    blocked: int = Field(0, ge=0)
    failed: int = Field(0, ge=0)
    canceled: int = Field(0, ge=0)
    ambiguous: int = Field(0, ge=0)


class WorkflowStageSummary(Contract):
    stage: StageName
    counts: StageStateCounts = Field(default_factory=StageStateCounts)
    first_started_at: datetime | None = None
    last_finished_at: datetime | None = None
    reserved_usd: DecimalString = Decimal("0")
    consumed_usd: DecimalString = Decimal("0")
    uncertain_usd: DecimalString = Decimal("0")


class WorkflowSpendSummary(Contract):
    reserved_usd: DecimalString = Decimal("0")
    consumed_usd: DecimalString = Decimal("0")
    uncertain_usd: DecimalString = Decimal("0")
    images_requested: int = Field(0, ge=0)
    images_succeeded: int = Field(0, ge=0)


class DevelopmentRunDetail(DevelopmentRunItem):
    params: DevelopmentRunCreate
    error: dict[str, JsonValue] | None
    cancel_requested_at: datetime | None
    stages: list[WorkflowStageSummary] = Field(default_factory=list)
    spend: WorkflowSpendSummary = Field(default_factory=WorkflowSpendSummary)


class WorkflowEventItem(Contract):
    id: UUID
    run_id: UUID
    stage_job_id: UUID | None
    stage: StageName | None
    event_type: str
    entity_id: UUID | None
    reason_code: str | None
    duration_ms: int | None
    provider: str | None
    model: str | None
    usage: ProviderUsage | None
    created_at: datetime


class RunCancel(Contract):
    reason: str | None = None


class StageRetry(Contract):
    confirm_ambiguous: bool = False


class StageRetryResult(Contract):
    id: UUID
    run_id: UUID
    state: str


class AIProviderStatus(Contract):
    operation: Literal["vision", "reasoning", "image"]
    provider: str
    model: str | None
    ready: bool
    reason_codes: list[str]


class AIUsageItem(Contract):
    id: UUID
    operation: str
    provider: str
    model: str | None
    workflow_run_id: UUID | None
    stage_job_id: UUID | None
    usage: ProviderUsage
    images: int | None
    cost_usd: DecimalString | None
    cost_status: CostStatus
    data_origin: DataOrigin
    created_at: datetime


# Brief is imported here as a public API DTO for generated clients.
BriefResponse = DesignerBriefV1
