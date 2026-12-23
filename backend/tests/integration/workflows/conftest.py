"""Fixtures and fake Wave B services for P2E workflow integration tests."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.ai.base import ReasoningProvider, VisionProvider
from app.core.settings import Settings
from app.models import (
    AnalysisInputManifest,
    BlankRevision,
    ConceptFamily,
    IdeaRevision,
    MarketProduct,
    ProductIdea,
    Source,
    Supplier,
    SupplierBlank,
)
from app.schemas.ai import StructuredRequest, VisionRequest
from app.schemas.creative import (
    DesignerBriefV1,
    ProductIdeaSpecV1,
    ValidationCheckV1,
    ValidationReportV1,
)
from app.schemas.enums import (
    AccessStatus,
    Availability,
    DataOrigin,
    IdeaPipelineStatus,
    SupplierApproval,
)
from app.storage import LocalObjectStore
from app.workflows.contracts import CandidateQuery, MatchOutcome
from app.workflows.visuals import VisualServiceImpl

SPEC_EXAMPLES_PATH = Path(__file__).resolve().parents[2] / "unit/schemas/spec_examples.json"


def load_sample_idea_spec(
    blank_revision_id: UUID, *, title: str = "SYNTHETIC Cat Ornament"
) -> ProductIdeaSpecV1:
    examples = json.loads(SPEC_EXAMPLES_PATH.read_text(encoding="utf-8"))["examples"]
    raw = next(e for e in examples if "title_en" in e)
    spec = ProductIdeaSpecV1.model_validate(raw)
    return spec.model_copy(update={"title_en": title, "blank_revision_id": blank_revision_id})


@pytest.fixture
def pg_sessions(db_engine):
    """Real committed Postgres sessions for multi-session worker & race tests."""
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    yield factory
    with db_engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE ai_budget_reservations, ai_usage_events, workflow_events, "
                "workflow_stage_jobs, workflow_runs, idea_visuals, idea_reviews, idea_references, "
                "idea_revisions, product_ideas, concept_families, image_generations, "
                "supplier_matches, sourcing_requests, print_templates, blank_revisions, "
                "supplier_blanks, suppliers, product_analyses, market_opportunity_scores, "
                "analysis_input_manifests, crawl_jobs, crawl_runs, market_products, sources "
                "RESTART IDENTITY CASCADE"
            )
        )


@dataclass
class FakeIntelligenceService:
    manifest_ids: list[UUID] = field(default_factory=list)
    fail_manifest_ids: dict[UUID, Exception] = field(default_factory=dict)
    analyze_calls: list[UUID] = field(default_factory=list)

    def build_manifest(self, session: Session, product_id: UUID, *, policy_version: str) -> UUID:
        return self.manifest_ids[0]

    def score(self, session: Session, manifest_id: UUID) -> UUID:
        return uuid4()

    def select_candidates(self, session: Session, query: CandidateQuery) -> list[UUID]:
        return list(self.manifest_ids[: query.max_candidates])

    async def analyze(
        self, sessions: Callable[[], Session], manifest_id: UUID, vision: VisionProvider
    ) -> UUID:
        self.analyze_calls.append(manifest_id)
        if manifest_id in self.fail_manifest_ids:
            raise self.fail_manifest_ids[manifest_id]
        await vision.analyze(
            VisionRequest(
                system_instruction="SYNTHETIC vision",
                untrusted_data_blocks=["{}"],
                response_json_schema={
                    "type": "object",
                    "properties": {"ok": {"type": "boolean"}},
                    "required": ["ok"],
                },
                max_output_tokens=64,
                images=[],
            )
        )
        return uuid4()


@dataclass
class FakeSupplierMatchingService:
    match_map: dict[UUID, UUID | None] = field(default_factory=dict)

    def match(self, session: Session, manifest_id: UUID, analysis_id: UUID | None) -> MatchOutcome:
        best = self.match_map.get(manifest_id)
        if best is None:
            return MatchOutcome(match_ids=[], best_match_id=None, sourcing_request_id=uuid4())
        return MatchOutcome(match_ids=[best], best_match_id=best, sourcing_request_id=None)


@dataclass
class FakeCreativeService:
    blank_revision_id: UUID
    ideas_per_match: int = 1
    fail_validation_titles: set[str] = field(default_factory=set)
    propose_calls: list[UUID] = field(default_factory=list)

    async def propose(
        self,
        sessions: Callable[[], Session],
        manifest_id: UUID,
        match_id: UUID,
        reasoning: ReasoningProvider,
        *,
        max_ideas: int,
        run_id: UUID | None,
    ) -> list[UUID]:
        self.propose_calls.append(match_id)
        await reasoning.generate(
            StructuredRequest(
                system_instruction="SYNTHETIC creative",
                untrusted_data_blocks=["{}"],
                response_json_schema={
                    "type": "object",
                    "properties": {"ok": {"type": "boolean"}},
                    "required": ["ok"],
                },
                max_output_tokens=64,
            )
        )
        count = min(max_ideas, self.ideas_per_match)
        rev_ids: list[UUID] = []
        with sessions() as session, session.begin():
            for idx in range(count):
                title = f"SYNTHETIC Idea {idx + 1}"
                fp = f"{uuid4().hex}{uuid4().hex}"[:64]
                fam = ConceptFamily(
                    product_type="ornament",
                    fingerprint=fp,
                    label=title,
                    data_origin=DataOrigin.FIXTURE,
                )
                session.add(fam)
                session.flush()
                idea = ProductIdea(
                    concept_family_id=fam.id,
                    fingerprint=fp,
                    pipeline_status=IdeaPipelineStatus.DRAFT,
                    workflow_run_id=run_id,
                    data_origin=DataOrigin.FIXTURE,
                )
                session.add(idea)
                session.flush()
                spec = load_sample_idea_spec(self.blank_revision_id, title=title)
                rev = IdeaRevision(
                    idea_id=idea.id,
                    revision=1,
                    spec=spec.model_dump(mode="json"),
                    spec_hash=fp,
                    blank_revision_id=self.blank_revision_id,
                    validation_status="passed",
                    validation={"checks": []},
                    provider="mock",
                    model=None,
                    prompt_version="creative.v1",
                    created_by="fake_creative",
                )
                session.add(rev)
                session.flush()
                idea.current_revision_id = rev.id
                rev_ids.append(rev.id)
        return rev_ids

    def validate(self, session: Session, idea_revision_id: UUID) -> ValidationReportV1:
        rev = session.get(IdeaRevision, idea_revision_id)
        assert rev is not None
        title = str((rev.spec or {}).get("title_en") or "")
        passed = title not in self.fail_validation_titles
        rev.validation_status = "passed" if passed else "failed"
        check = ValidationCheckV1(
            code="spec_valid",
            passed=passed,
            severity="error",
            message="ok" if passed else "failed",
            path="title_en",
        )
        report = ValidationReportV1(checks=[check])
        rev.validation = report.model_dump(mode="json")
        session.flush()
        return report

    def brief(self, session: Session, idea_id: UUID) -> DesignerBriefV1:
        raise NotImplementedError


@dataclass
class FakeRegistry:
    intelligence: Any
    suppliers: Any
    creative: Any
    visuals: VisualServiceImpl


def seed_fixture_world(session: Session, *, num_manifests: int = 2) -> dict[str, Any]:
    source = session.scalars(
        select(Source).where(Source.domain == "pawfecthouse.com")
    ).one_or_none()
    if source is None:
        source = Source(
            domain="pawfecthouse.com",
            access_status=AccessStatus.APPROVED,
            config={},
            permission_scope={"levels": ["discovery", "detail"]},
            rate_limit={"requests_per_second": 1, "max_requests_per_run": 100},
            retention_policy={"raw_days": 30},
        )
        session.add(source)
        session.flush()

    supplier = Supplier(
        code=f"sup-{uuid4().hex[:8]}",
        name="SYNTHETIC Supplier",
        approval_status=SupplierApproval.APPROVED,
        data_origin=DataOrigin.FIXTURE,
    )
    session.add(supplier)
    session.flush()

    blank = SupplierBlank(
        supplier_id=supplier.id,
        sku="ORN-ROUND-01",
        variant_key="3in",
    )
    session.add(blank)
    session.flush()

    blank_rev = BlankRevision(
        blank_id=blank.id,
        revision=1,
        spec={"shape": "circle", "product_type": "ornament", "material": "ceramic"},
        content_hash=uuid4().hex * 2,
        product_type="ornament",
        material="ceramic",
        shape="circle",
        market="US",
        approval_status=SupplierApproval.APPROVED,
        availability=Availability.AVAILABLE,
        data_origin=DataOrigin.FIXTURE,
    )
    session.add(blank_rev)
    session.flush()
    blank.current_revision_id = blank_rev.id

    manifests: list[UUID] = []
    for idx in range(num_manifests):
        url = f"https://pawfecthouse.com/products/p-{idx}-{uuid4().hex[:6]}"
        prod = MarketProduct(
            source_id=source.id,
            external_product_id=f"prod-{idx}-{uuid4().hex[:6]}",
            canonical_url=url,
            source_url=url,
            title=f"SYNTHETIC Product {idx}",
            data_origin=DataOrigin.FIXTURE,
        )
        session.add(prod)
        session.flush()
        manifest = AnalysisInputManifest(
            product_id=prod.id,
            input_hash=uuid4().hex * 2,
            policy_version="manifest.v1",
            manifest={"product_id": str(prod.id)},
            data_origin=DataOrigin.FIXTURE,
        )
        session.add(manifest)
        session.flush()
        manifests.append(manifest.id)

    session.flush()
    return {
        "source_id": source.id,
        "supplier_id": supplier.id,
        "blank_revision_id": blank_rev.id,
        "manifest_ids": manifests,
    }


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        object_storage_path=tmp_path / "objects",
        muse_provider="mock",
        ai_image_provider="mock",
        ai_live_enabled=False,
        ai_workflow_enabled=False,
    )


def make_store(settings: Settings) -> LocalObjectStore:
    return LocalObjectStore(settings.object_storage_path)
