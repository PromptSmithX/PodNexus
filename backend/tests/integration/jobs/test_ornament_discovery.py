from sqlalchemy import select

from app.core.settings import Settings
from app.jobs.handlers import persist
from app.models import CrawlJob
from app.schemas.api import DiscoverCollectionPayload
from app.schemas.enums import DataOrigin, JobType
from app.schemas.extraction import DiscoveryPage
from tests.api.factories import Factory


def test_linked_ornament_collections_are_enqueued_once_per_run(db_session):
    factory = Factory(db_session)
    source = factory.source()
    run = factory.run(source, levels=["discovery"])
    url = f"https://{source.domain}/pages/ornament"
    job = factory.job(
        run,
        job_type=JobType.DISCOVER_COLLECTION,
        target_url=url,
        payload=DiscoverCollectionPayload(collection_url=url).model_dump(mode="json"),
    )
    collection = f"https://{source.domain}/collections/family-ornament"
    result = DiscoveryPage(
        collection_url=url,
        products=[],
        collection_urls=[collection, collection + "?utm_source=test"],
        parser_version="test",
        selector_version="test",
        data_origin=DataOrigin.FIXTURE,
    )
    for _ in range(2):
        persist(db_session, run, job, result, [], Settings(), raw_ids={}, allow_raw=False)
    linked = list(
        db_session.scalars(
            select(CrawlJob).where(CrawlJob.run_id == run.id, CrawlJob.target_url == collection)
        )
    )
    assert len(linked) == 1
    assert linked[0].job_type == JobType.DISCOVER_COLLECTION
