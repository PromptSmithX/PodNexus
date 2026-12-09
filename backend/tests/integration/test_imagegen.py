from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.imagegen.provider import MockProvider, ProviderError
from app.imagegen.worker import process_next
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
