"""Standalone queued-analysis executor; scheduling belongs to the shared worker."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.registry import Providers
from app.intelligence.vision import analyze, cache_key, provider_identity
from app.models import AnalysisInputManifest, ProductAnalysis
from app.schemas.enums import AnalysisStatus
from app.storage import ObjectStore


async def run_pending_analyses(
    sessions: Callable[[], Session],
    providers: Providers,
    limit: int = 10,
    *,
    store: ObjectStore | None = None,
) -> list[UUID]:
    if not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")
    provider, model = provider_identity(providers.vision)
    with sessions() as session:
        rows = session.execute(
            select(ProductAnalysis, AnalysisInputManifest)
            .join(AnalysisInputManifest)
            .where(
                ProductAnalysis.status == AnalysisStatus.QUEUED,
                ProductAnalysis.provider == provider,
                ProductAnalysis.model.is_(None)
                if model is None
                else ProductAnalysis.model == model,
            )
            .order_by(ProductAnalysis.created_at, ProductAnalysis.id)
            .limit(limit)
        ).all()
        manifest_ids = []
        for row, manifest in rows:
            if row.cache_key == cache_key(manifest, provider, model):
                manifest_ids.append(manifest.id)
            else:
                row.status = AnalysisStatus.FAILED
                row.error = {"code": "configuration_changed", "retryable": False}
        session.commit()
    return [
        await analyze(sessions, manifest_id, providers.vision, store=store)
        for manifest_id in manifest_ids
    ]
