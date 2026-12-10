from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.schemas.enums import MarketMode, PipelineKind, ProviderProfile, RunProfile, WorkflowMode
from app.schemas.extraction import Contract, DecimalString


class DevelopmentRunCreate(Contract):
    profile: RunProfile = RunProfile.LEGACY
    pipeline: PipelineKind = PipelineKind.LEGACY
    market_mode: MarketMode = MarketMode.EXISTING
    max_muse_submissions: int = Field(0, ge=0, le=400)
    max_artwork_ideas: int = Field(0, ge=0, le=100)
    mode: WorkflowMode
    provider_profile: ProviderProfile = ProviderProfile.MOCK
    market_source_ids: list[UUID]
    # Optional: test exactly these market products (e.g. richly personalized ones).
    market_product_ids: list[UUID] = Field(default_factory=list, max_length=20)
    supplier_ids: list[UUID]
    market: str = Field(min_length=1)
    target_ideas: int = Field(ge=1, le=100)
    max_candidates: int = Field(ge=1, le=200)
    max_images: int = Field(ge=0, le=400)
    max_cost_usd: DecimalString = Field(ge=0)
    snapshot_cutoff: datetime | None
    reuse_existing_crawl: bool = True


class RunCountersV2(Contract):
    eligible: int = Field(0, ge=0)
    analyzed: int = Field(0, ge=0)
    matched: int = Field(0, ge=0)
    sourcing_required: int = Field(0, ge=0)
    ideas_proposed: int = Field(0, ge=0)
    duplicate_rejected: int = Field(0, ge=0)
    validation_failed: int = Field(0, ge=0)
    qa_failed: int = Field(0, ge=0)
    images_succeeded: int = Field(0, ge=0)
    review_ready: int = Field(0, ge=0)
    plans_created: int = Field(0, ge=0)
    tasks_succeeded: int = Field(0, ge=0)
    tasks_failed: int = Field(0, ge=0)
    tasks_blocked: int = Field(0, ge=0)
    muse_submissions: int = Field(0, ge=0)
    assets_created: int = Field(0, ge=0)
    qa_passed: int = Field(0, ge=0)
    packages_validated: int = Field(0, ge=0)
