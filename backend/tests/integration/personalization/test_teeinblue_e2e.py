from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.main import create_app
from app.cli import seed
from app.core.settings import Settings
from app.db import get_session
from app.jobs.worker import Worker
from app.models import CrawlJob, MarketProduct, PersonalizationConfig, Source
from app.schemas.enums import Coverage, JobState, JobType


async def test_pawfecthouse_live_teeinblue_e2e(
    db_session: Session, monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_KEYS", "")
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:3000")

    seed(db_session)
    db_session.flush()

    source = db_session.scalars(select(Source).where(Source.domain == "pawfecthouse.com")).one()
    assert "api.teeinblue.com" in (source.config or {}).get("allowed_hosts", [])

    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session

    with TestClient(app) as client:
        created = client.post(
            "/api/v1/crawl-runs",
            json={
                "source_id": str(source.id),
                "mode": "fixture",
                "fixture_set": "pawfecthouse_live",
                "levels": ["discovery", "detail", "personalization"],
                "limits": {"max_products": 100, "max_pages": 5},
            },
        )
        assert created.status_code == 202
        run_id = created.json()["id"]

        sessions = sessionmaker(
            bind=db_session.bind,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        worker = Worker(
            sessions,
            settings=Settings(object_storage_path=tmp_path, crawl_live_enabled=False),
        )
        processed = await worker.drain(run_id=run_id)
        assert processed > 0

        jobs = list(
            db_session.scalars(select(CrawlJob).where(CrawlJob.run_id == run_id)).all()
        )
        pers_jobs = [j for j in jobs if j.job_type == JobType.EXTRACT_PERSONALIZATION]
        assert len(pers_jobs) == 4
        assert all(j.state == JobState.SUCCEEDED for j in pers_jobs)

        complete_configs = list(
            db_session.scalars(
                select(PersonalizationConfig).where(
                    PersonalizationConfig.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE
                )
            ).all()
        )
        assert len(complete_configs) == 4

        products = list(
            db_session.scalars(
                select(MarketProduct).where(MarketProduct.has_personalization.is_(True))
            ).all()
        )
        assert len(products) == 4
