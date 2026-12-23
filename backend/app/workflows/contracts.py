from collections.abc import Callable
from datetime import datetime
from typing import Protocol
from uuid import UUID

from pydantic import Field
from sqlalchemy.orm import Session

from app.ai.base import ReasoningProvider, VisionProvider
from app.schemas.creative import DesignerBriefV1, ValidationReportV1
from app.schemas.enums import DataOrigin, VisualRole
from app.schemas.extraction import Contract


class CandidateQuery(Contract):
    data_origin: DataOrigin
    market_source_ids: list[UUID]
    market_product_ids: list[UUID] = Field(default_factory=list)
    market: str
    max_candidates: int = Field(ge=1, le=200)
    snapshot_cutoff: datetime | None
    policy_version: str = "manifest.v1"
    skip_photo_upload: bool = True


class MatchOutcome(Contract):
    match_ids: list[UUID]
    best_match_id: UUID | None
    sourcing_request_id: UUID | None


class IntelligenceService(Protocol):
    def build_manifest(
        self, session: Session, product_id: UUID, *, policy_version: str
    ) -> UUID: ...
    def score(self, session: Session, manifest_id: UUID) -> UUID: ...
    def select_candidates(self, session: Session, query: CandidateQuery) -> list[UUID]: ...
    async def analyze(
        self, sessions: Callable[[], Session], manifest_id: UUID, vision: VisionProvider
    ) -> UUID: ...


class SupplierMatchingService(Protocol):
    def match(
        self, session: Session, manifest_id: UUID, analysis_id: UUID | None
    ) -> MatchOutcome: ...


class CreativeService(Protocol):
    async def propose(
        self,
        sessions: Callable[[], Session],
        manifest_id: UUID,
        match_id: UUID,
        reasoning: ReasoningProvider,
        *,
        max_ideas: int,
        run_id: UUID | None,
    ) -> list[UUID]: ...
    def validate(self, session: Session, idea_revision_id: UUID) -> ValidationReportV1: ...
    def brief(self, session: Session, idea_id: UUID) -> DesignerBriefV1: ...


class VisualService(Protocol):
    def request_visuals(
        self,
        session: Session,
        idea_revision_id: UUID,
        *,
        roles: list[VisualRole],
        run_id: UUID | None,
    ) -> list[UUID]: ...


class ServiceRegistry(Protocol):
    """Stage handlers depend on this registry, never import another owner's implementation."""

    intelligence: IntelligenceService
    suppliers: SupplierMatchingService
    creative: CreativeService
    visuals: VisualService
