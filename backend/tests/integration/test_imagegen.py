from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.imagegen.provider import MockProvider, ProviderError
from app.imagegen.worker import process_next
from app.jobs.worker import Worker
from app.models import ImageGeneration, utcnow
from app.storage import LocalObjectStore


@pytest.fixture
def rig(db_session, tmp_path, monkeypatch):
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    settings = Settings(muse_provider="mock", object_storage_path=tmp_path)
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        yield client, settings, LocalObjectStore(tmp_path)


class BorrowSession:
    def __init__(self, session):
        self.session = session

    def __enter__(self):
        return self.session

    def __exit__(self, *args):
        pass


async def run(db_session, rig, bridge=None):
    _, settings, store = rig
    db_session.commit()
    return await process_next(
        lambda: BorrowSession(db_session),
        settings,
        store,
        "test-owner",
        provider=bridge,
        poll_interval=0,
    )


async def test_mock_full_flow_and_stored_output(db_session, rig):
    client, _, _ = rig
    response = client.post(
        "/api/v1/image-generations", data={"prompt": "offline example", "repeat": 2}
    )
    assert response.status_code == 202
    generation_id = response.json()["id"]
    assert await run(db_session, rig)
    for _ in range(4):  # two status checks and two individual output downloads
        assert await run(db_session, rig)
    item = client.get(f"/api/v1/image-generations/{generation_id}").json()
    assert item["status"] == "succeeded"
    assert len(item["outputs"]) == 2
    assert "key" not in item["outputs"][0]
    image = client.get(f"/api/v1/image-generations/{generation_id}/outputs/0")
    assert image.status_code == 200
    assert image.content.startswith(b"\x89PNG")
    assert client.get(f"/api/v1/image-generations/{generation_id}/outputs/-1").status_code == 404


async def test_ambiguous_submit_never_replayed(db_session, rig):
    class Ambiguous(MockProvider):
        calls = 0

        async def submit(self, body, key):
            self.calls += 1
            raise ProviderError("submit_ambiguous")

    bridge = Ambiguous()
    client, _, _ = rig
    item = client.post("/api/v1/image-generations", data={"prompt": "example"}).json()
    await run(db_session, rig, bridge)
    assert client.get(f"/api/v1/image-generations/{item['id']}").json()["status"] == "ambiguous"
    assert not await run(db_session, rig, bridge)
    assert bridge.calls == 1
    assert client.post(f"/api/v1/image-generations/{item['id']}/retry", json={}).status_code == 409
    retry = client.post(
        f"/api/v1/image-generations/{item['id']}/retry", json={"confirm_ambiguous": True}
    )
    assert retry.status_code == 202
    assert retry.json()["id"] != item["id"]


@pytest.mark.parametrize("recover_status", ["submitting", "running"])
async def test_crashed_submit_is_ambiguous_and_running_resumes(db_session, rig, recover_status):
    class NeverSubmit(MockProvider):
        async def submit(self, *args):
            pytest.fail("must not resubmit")

    item = ImageGeneration(
        id=uuid4(),
        prompt="example",
        mode="text",
        repeat=1,
        status="submitting",
        idempotency_key=str(uuid4()),
        lease_until=utcnow() - timedelta(seconds=1),
    )
    db_session.add(item)
    await run(db_session, rig, NeverSubmit())
    db_session.refresh(item)
    assert item.status == "ambiguous"
    # Even if the status write lagged the persisted job IDs, recovery resumes polling.
    item.status = recover_status
    item.muse_job_ids = ["existing-job"]
    item_id = item.id
    await run(db_session, rig, NeverSubmit())
    await run(db_session, rig, NeverSubmit())
    item = db_session.get(ImageGeneration, item_id)
    assert item.status == "succeeded"


@pytest.mark.parametrize("code", ["needs_login", "quota_limited", "content_refused"])
async def test_terminal_errors_no_retry(db_session, rig, code):
    class Terminal(MockProvider):
        async def submit(self, body, key):
            raise ProviderError(code)

    item = rig[0].post("/api/v1/image-generations", data={"prompt": "example"}).json()
    await run(db_session, rig, Terminal())
    assert not await run(db_session, rig, Terminal())
    result = rig[0].get(f"/api/v1/image-generations/{item['id']}").json()
    assert result["status"] == "failed"
    assert result["error"]["code"] == code


def test_validation_paging_and_auth(rig, monkeypatch):
    client, _, _ = rig
    assert (
        client.post("/api/v1/image-generations", data={"prompt": " ", "repeat": 5}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/image-generations",
            data={"prompt": "example"},
            files={"reference": ("x.png", b"invalid", "image/png")},
        ).status_code
        == 422
    )
    for i in range(3):
        assert (
            client.post("/api/v1/image-generations", data={"prompt": f"example {i}"}).status_code
            == 202
        )
    first = client.get("/api/v1/image-generations?limit=2").json()
    second = client.get(f"/api/v1/image-generations?limit=2&cursor={first['next_cursor']}").json()
    assert first["has_more"] and len(second["items"]) == 1
    monkeypatch.setenv("DEV_DEMO_ROLE", "researcher")
    assert client.post("/api/v1/muse/login").status_code == 403
    assert client.post("/api/v1/image-generations", data={"prompt": "example"}).status_code == 403


async def test_crawl_runs_between_two_polls_of_same_generation(db_session, rig, monkeypatch):
    from types import SimpleNamespace

    events = []
    deadline = utcnow() + timedelta(seconds=120)
    item = ImageGeneration(
        id=uuid4(),
        prompt="example",
        mode="text",
        repeat=1,
        status="running",
        idempotency_key=str(uuid4()),
        muse_job_ids=["job-1"],
        poll_deadline_at=deadline,
    )
    db_session.add(item)
    db_session.commit()
    generation_id = item.id

    class Bridge(MockProvider):
        polls = 0

        async def job(self, job_id):
            events.append("poll")
            self.polls += 1
            return {"status": "running"} if self.polls == 1 else await super().job(job_id)

        async def asset(self, asset_id):
            events.append("download")
            return await super().asset(asset_id)

    bridge = Bridge()

    def sessions():
        return BorrowSession(db_session)

    async def tick(*args):
        return await process_next(
            sessions, rig[1], rig[2], "owner", provider=bridge, poll_interval=0
        )

    monkeypatch.setattr("app.jobs.worker.process_image", tick)
    monkeypatch.setattr("app.jobs.worker.recover_expired", lambda *a, **kw: None)
    claims = iter([SimpleNamespace(id=uuid4()), None, None, None])
    monkeypatch.setattr("app.jobs.worker.claim", lambda *a, **kw: next(claims))
    worker = Worker(sessions=sessions, settings=rig[1], store=rig[2])

    async def crawl(job_id):
        events.append("crawl")
        current = db_session.get(ImageGeneration, generation_id)
        assert current.lease_owner is None and current.lease_until is None
        assert current.status == "running" and current.poll_deadline_at == deadline
        db_session.commit()

    monkeypatch.setattr(worker, "execute", crawl)
    await worker.drain()
    assert events == ["poll", "crawl", "poll", "download"]


async def test_poll_backoff_releases_lease_and_keeps_deadline(db_session, rig):
    class Temporary(MockProvider):
        async def job(self, job_id):
            raise ProviderError("bridge_unavailable", retryable=True)

    deadline = utcnow() + timedelta(seconds=120)
    item = ImageGeneration(
        id=uuid4(),
        prompt="example",
        mode="text",
        repeat=1,
        status="running",
        idempotency_key=str(uuid4()),
        muse_job_ids=["job-1"],
        poll_deadline_at=deadline,
    )
    db_session.add(item)
    generation_id = item.id
    await run(db_session, rig, Temporary())
    current = db_session.get(ImageGeneration, generation_id)
    assert current.status == "running" and current.attempt == 1
    assert current.available_at > utcnow()
    assert current.lease_owner is None and current.lease_until is None
    assert current.poll_deadline_at == deadline
    current.poll_deadline_at = utcnow() - timedelta(seconds=1)
    current.available_at = utcnow()
    await run(db_session, rig, Temporary())
    current = db_session.get(ImageGeneration, generation_id)
    assert current.status == "failed"
    assert current.error["code"] == "deadline_exceeded"


@pytest.mark.parametrize(
    "code,expected", [("bridge_unreachable", "queued"), ("bridge_unavailable", "ambiguous")]
)
async def test_submit_requeues_only_definite_pre_send_failure(db_session, rig, code, expected):
    class Bridge(MockProvider):
        async def submit(self, body, key):
            raise ProviderError(code, retryable=True)

    created = rig[0].post("/api/v1/image-generations", data={"prompt": "example"}).json()
    await run(db_session, rig, Bridge())
    result = rig[0].get(f"/api/v1/image-generations/{created['id']}").json()
    assert result["status"] == expected


@pytest.mark.parametrize("age_seconds,expected", [(30, "running"), (900, "ambiguous")])
async def test_needs_review_is_watched_for_a_grace_then_ambiguous(
    db_session, rig, age_seconds, expected
):
    updated = (utcnow() - timedelta(seconds=age_seconds)).isoformat().replace("+00:00", "Z")

    class Review(MockProvider):
        async def job(self, job_id):
            return {"id": job_id, "status": "needs_review", "updated_at": updated}

    item = ImageGeneration(
        id=uuid4(),
        prompt="example",
        mode="text",
        repeat=1,
        status="running",
        idempotency_key=str(uuid4()),
        muse_job_ids=["job-1"],
        poll_deadline_at=utcnow() + timedelta(seconds=600),
    )
    db_session.add(item)
    generation_id = item.id
    await run(db_session, rig, Review())
    current = db_session.get(ImageGeneration, generation_id)
    assert current.status == expected
    if expected == "running":
        assert current.available_at > utcnow()
