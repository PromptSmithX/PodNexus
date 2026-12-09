from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from app.core.settings import Settings
from app.jobs.worker import Worker
from app.storage import LocalObjectStore


async def test_image_and_crawl_work_alternate(monkeypatch, tmp_path):
    events = []
    ids = [uuid4(), uuid4()]
    claims = iter([SimpleNamespace(id=i) for i in ids] + [None, None])
    image_claims = iter([True, True, True, False])
    monkeypatch.setattr("app.jobs.worker.recover_expired", lambda *a, **kw: None)
    monkeypatch.setattr("app.jobs.worker.claim", lambda *a, **kw: next(claims))

    async def image(*args):
        found = next(image_claims)
        if found:
            events.append("image")
        return found

    async def crawl(job_id):
        events.append("crawl")

    monkeypatch.setattr("app.jobs.worker.process_image", image)
    worker = Worker(
        sessions=MagicMock(),
        settings=Settings(muse_provider="mock"),
        store=LocalObjectStore(tmp_path),
    )
    monkeypatch.setattr(worker, "execute", crawl)
    assert await worker.drain() == 5
    assert events == ["image", "crawl", "image", "crawl", "image"]
