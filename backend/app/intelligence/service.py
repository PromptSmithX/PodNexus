from collections import Counter
from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import VisionProvider
from app.intelligence import manifests, scoring
from app.intelligence.vision import analyze
from app.models import AnalysisInputManifest, MarketOpportunityScore, MarketProduct
from app.storage import ObjectStore
from app.workflows.contracts import CandidateQuery

DIVERSITY_CAP_PER_TYPE_NICHE = 5


class IntelligenceServiceImpl:
    def __init__(self, store: ObjectStore | None = None) -> None:
        self.store = store

    def build_manifest(self, session: Session, product_id: UUID, *, policy_version: str) -> UUID:
        return manifests.build_manifest(
            session, product_id, policy_version=policy_version, store=self.store
        )

    def score(self, session: Session, manifest_id: UUID) -> UUID:
        return scoring.score_manifest(session, manifest_id, store=self.store)

    def select_candidates(self, session: Session, query: CandidateQuery) -> list[UUID]:
        statement = select(MarketProduct).where(
            MarketProduct.data_origin == query.data_origin,
            MarketProduct.has_photo_upload.is_(False),
            MarketProduct.is_prompt_eligible.is_(True),
        )
        if query.market_source_ids:
            statement = statement.where(MarketProduct.source_id.in_(query.market_source_ids))
        if query.market_product_ids:
            statement = statement.where(MarketProduct.id.in_(query.market_product_ids))
        products = list(session.scalars(statement.order_by(MarketProduct.id)))
        candidates = []
        for product in products:
            if (
                manifests.latest_snapshot(session, product, query.snapshot_cutoff, query.market)
                is None
            ):
                continue
            identity = manifests.build_manifest(
                session,
                product.id,
                policy_version=query.policy_version,
                cutoff=query.snapshot_cutoff,
                market=query.market,
                store=self.store,
            )
            row = session.get(AnalysisInputManifest, identity)
            assert row is not None
            candidates.append((row, manifests.load_bundle(row, self.store)))
        peers = [bundle for _, bundle in candidates]
        ranked = []
        for row, bundle in candidates:
            score_id = scoring.score_manifest(session, row.id, peers=peers, store=self.store)
            score = session.get(MarketOpportunityScore, score_id)
            assert score is not None
            ranked.append((row, bundle, score))
        ranked.sort(
            key=lambda item: (
                item[2].score is None,
                -(item[2].score if item[2].score is not None else item[2].coverage),
                str(item[0].id),
            )
        )
        counts: Counter[tuple[str | None, str | None]] = Counter()
        result = []
        for row, bundle, _score in ranked:
            title = (bundle.get("title") or "").lower()
            niche = next(
                (word for word in ("friendship", "family", "pet", "memorial") if word in title),
                None,
            )
            group = (bundle["observed"].get("product_type"), niche)
            if counts[group] >= DIVERSITY_CAP_PER_TYPE_NICHE:
                continue
            counts[group] += 1
            result.append(row.id)
            if len(result) == query.max_candidates:
                break
        return result

    async def analyze(
        self, sessions: Callable[[], Session], manifest_id: UUID, vision: VisionProvider
    ) -> UUID:
        return await analyze(sessions, manifest_id, vision, store=self.store)
