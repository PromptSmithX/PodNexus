"""Integration tests for the end-to-end face swap flow."""

import json
from datetime import timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.ai.providers.mock import MockStructuredProvider
from app.api.auth import authenticate, require_admin
from app.api.main import create_app
from app.core.settings import Settings
from app.db import get_session
from app.face_swap.worker import process_next_face_swap
from app.imagegen.worker import process_next as process_image
from app.models import (
    AIUsageEvent,
    FaceSwap,
    ImageGeneration,
    MarketProduct,
    ProductImage,
    Source,
    utcnow,
)
from app.schemas.enums import DataOrigin
from app.storage import LocalObjectStore, content_key

pytestmark = pytest.mark.database


def _png_bytes(color: tuple[int, int, int] = (200, 100, 50)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_face_swap_end_to_end(db_session, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OBJECT_STORAGE_PATH", str(tmp_path))
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    app = create_app()
    app.dependency_overrides[authenticate] = lambda: "test-user"
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    app.dependency_overrides[get_session] = lambda: db_session
    client = TestClient(app)
    admin_headers = {}
    store = LocalObjectStore(tmp_path)
    ref_bytes = _png_bytes((10, 20, 30))
    ref_key = content_key(ref_bytes)
    store.put(ref_key, ref_bytes)

    src = Source(id=uuid4(), domain="example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://example.com/p",
        source_url="https://example.com/p",
        title="Test Shirt",
        data_origin=DataOrigin.FIXTURE,
    )
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://example.com/p.png",
        storage_key=ref_key,
        mime_type="image/png",
    )
    db_session.add_all([src, prod, pimg])
    db_session.commit()

    face_bytes = _png_bytes((200, 210, 220))
    resp = client.post(
        "/api/v1/face-swaps",
        headers=admin_headers,
        data={"product_image_id": str(pimg.id)},
        files={"face": ("face.png", face_bytes, "image/png")},
    )
    assert resp.status_code == 202, resp.text
    created = resp.json()
    assert created["status"] == "prompting"
    face_swap_id = created["id"]

    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    settings = Settings(
        object_storage_path=str(tmp_path),
        muse_provider="mock",
        ai_budget_unlimited=True,
    )
    vision = MockStructuredProvider(
        fixtures={
            "FaceSwapPromptV1": lambda _k, _s: {
                "prompt": "Put the face from image 2 onto the character in image 1.",
                "target_note": "main character",
            }
        }
    )

    assert (
        await process_next_face_swap(sessions, settings, store, "worker-1", vision=vision) is True
    )

    db_session.expire_all()
    gen = db_session.scalar(select(ImageGeneration).where(ImageGeneration.job_type == "face_swap"))
    assert gen is not None
    assert gen.prompt == "Put the face from image 2 onto the character in image 1."
    assert json.loads(gen.reference_key or "[]") == [ref_key, content_key(face_bytes)]

    # Run image worker with Muse MockProvider (submit + poll)
    for _ in range(5):
        if gen.status not in ("queued", "submitting", "running"):
            break
        gen.available_at = utcnow()
        db_session.commit()
        await process_image(sessions, settings, store, "worker-1")
        db_session.expire_all()

    get_resp = client.get(f"/api/v1/face-swaps/{face_swap_id}", headers=admin_headers)
    assert get_resp.status_code == 200
    body = get_resp.json()
    assert body["status"] == "succeeded", (body, gen.status, gen.error)
    assert body["output_count"] >= 1
    assert body["target_note"] == "main character"

    usage = db_session.scalar(
        select(AIUsageEvent).where(AIUsageEvent.operation == "face_swap_prompt")
    )
    assert usage is not None


def test_face_swap_validation_errors(db_session, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OBJECT_STORAGE_PATH", str(tmp_path))
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    app = create_app()
    app.dependency_overrides[authenticate] = lambda: "test-user"
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    app.dependency_overrides[get_session] = lambda: db_session
    client = TestClient(app)
    admin_headers = {}
    src = Source(id=uuid4(), domain="example.org")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://example.org/p",
        source_url="https://example.org/p",
        title="No Image Shirt",
        data_origin=DataOrigin.FIXTURE,
    )
    pimg_no_key = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="http://example.org/p.png",  # non-https
        storage_key=None,
    )
    pimg_https = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://example.org/p2.png",
        storage_key=None,
    )
    pimg_ok = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://example.org/p3.png",
        storage_key="some-key",
    )
    db_session.add_all([src, prod, pimg_no_key, pimg_https, pimg_ok])
    db_session.commit()

    resp1 = client.post(
        "/api/v1/face-swaps",
        headers=admin_headers,
        data={"product_image_id": str(pimg_no_key.id)},
        files={"face": ("face.png", _png_bytes(), "image/png")},
    )
    assert resp1.status_code == 422

    resp_https = client.post(
        "/api/v1/face-swaps",
        headers=admin_headers,
        data={"product_image_id": str(pimg_https.id)},
        files={"face": ("face.png", _png_bytes(), "image/png")},
    )
    assert resp_https.status_code == 202

    resp2 = client.post(
        "/api/v1/face-swaps",
        headers=admin_headers,
        data={"product_image_id": str(pimg_ok.id)},
        files={"face": ("bad.txt", b"not-an-image", "text/plain")},
    )
    assert resp2.status_code == 422


def test_product_image_content_detects_mime_from_bytes(db_session, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OBJECT_STORAGE_PATH", str(tmp_path))
    app = create_app()
    app.dependency_overrides[authenticate] = lambda: "test-user"
    app.dependency_overrides[get_session] = lambda: db_session
    client = TestClient(app)

    buf = BytesIO()
    Image.new("RGB", (16, 16), (1, 2, 3)).save(buf, format="JPEG")
    jpeg_bytes = buf.getvalue()
    key = content_key(jpeg_bytes)
    LocalObjectStore(tmp_path).put(key, jpeg_bytes)

    src = Source(id=uuid4(), domain="mime-api.example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://mime-api.example.com/p",
        source_url="https://mime-api.example.com/p",
        title="JPEG Shirt",
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(prod)
    db_session.flush()
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://mime-api.example.com/p.jpg",
        storage_key=key,
        mime_type="image/png",  # intentionally wrong metadata
    )
    db_session.add(pimg)
    db_session.commit()

    resp = client.get(f"/api/v1/face-swaps/product-images/{pimg.id}/content")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/jpeg")


@pytest.mark.asyncio
async def test_attempts_exhausted_fails_without_calling_vision(db_session, tmp_path) -> None:
    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    store = LocalObjectStore(tmp_path)

    src = Source(id=uuid4(), domain="exhausted.example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://exhausted.example.com/p",
        source_url="https://exhausted.example.com/p",
        title="Exhausted Shirt",
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(prod)
    db_session.flush()
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://exhausted.example.com/p.png",
        storage_key="k1",
        mime_type="image/png",
    )
    db_session.add(pimg)
    db_session.flush()
    fs = FaceSwap(
        id=uuid4(),
        product_id=prod.id,
        product_image_id=pimg.id,
        reference_key="k1",
        face_key="k2",
        face_mime="image/png",
        status="prompting",
        attempt=3,
    )
    db_session.add(fs)
    db_session.commit()

    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)
    assert await process_next_face_swap(sessions, settings, store, "worker-1") is True

    db_session.expire_all()
    updated = db_session.get(FaceSwap, fs.id)
    assert updated is not None
    assert updated.status == "failed"
    assert updated.error is not None
    assert updated.error["code"] == "attempts_exhausted"


@pytest.mark.asyncio
async def test_worker_downloads_missing_reference_on_demand(db_session, tmp_path) -> None:
    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    store = LocalObjectStore(tmp_path)
    ref_bytes = _png_bytes((5, 15, 25))
    ref_key = content_key(ref_bytes)
    face_bytes = _png_bytes((200, 150, 100))
    face_key = content_key(face_bytes)
    store.put(face_key, face_bytes)

    src = Source(id=uuid4(), domain="ondemand.example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://ondemand.example.com/p",
        source_url="https://ondemand.example.com/p",
        title="On Demand Shirt",
        data_origin=DataOrigin.AUTHORIZED_LIVE,
    )
    db_session.add(prod)
    db_session.flush()
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://ondemand.example.com/p.png",
        storage_key=None,
    )
    db_session.add(pimg)
    db_session.flush()
    fs = FaceSwap(
        id=uuid4(),
        product_id=prod.id,
        product_image_id=pimg.id,
        reference_key=None,
        face_key=face_key,
        face_mime="image/png",
        status="prompting",
    )
    db_session.add(fs)
    db_session.commit()

    async def fake_download(_sessions, _settings, _store, image_id):
        _store.put(ref_key, ref_bytes)
        with _sessions() as s, s.begin():
            row = s.get(ProductImage, image_id)
            assert row is not None
            row.storage_key = ref_key
        return "downloaded"

    settings = Settings(
        object_storage_path=str(tmp_path),
        crawl_live_enabled=True,
        ai_budget_unlimited=True,
    )
    vision = MockStructuredProvider(
        fixtures={
            "FaceSwapPromptV1": lambda _k, _s: {
                "prompt": "Swap face 2 onto character 1.",
                "target_note": "character",
            }
        }
    )
    assert (
        await process_next_face_swap(
            sessions, settings, store, "w1", vision=vision, download=fake_download
        )
        is True
    )
    db_session.expire_all()
    gen = db_session.scalar(select(ImageGeneration).where(ImageGeneration.job_type == "face_swap"))
    assert gen is not None
    assert json.loads(gen.reference_key or "[]") == [ref_key, face_key]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("crawl_live", "outcome", "expected_status", "expected_code"),
    [
        (False, "downloaded", "failed", "live_fetch_disabled"),
        (True, "failed", "failed", "reference_download_failed"),
        (True, "deferred", "prompting", None),
    ],
)
async def test_worker_on_demand_download_edge_cases(
    db_session, tmp_path, crawl_live, outcome, expected_status, expected_code
) -> None:
    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    store = LocalObjectStore(tmp_path)

    src = Source(id=uuid4(), domain=f"edge-{uuid4().hex[:6]}.example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url=f"https://{src.domain}/p",
        source_url=f"https://{src.domain}/p",
        title="Edge Shirt",
        data_origin=DataOrigin.AUTHORIZED_LIVE,
    )
    db_session.add(prod)
    db_session.flush()
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url=f"https://{src.domain}/p.png",
        storage_key=None,
    )
    db_session.add(pimg)
    db_session.flush()
    before = utcnow()
    fs = FaceSwap(
        id=uuid4(),
        product_id=prod.id,
        product_image_id=pimg.id,
        reference_key=None,
        face_key="fk",
        face_mime="image/png",
        status="prompting",
        attempt=0,
    )
    db_session.add(fs)
    db_session.commit()

    async def fake_download(_sessions, _settings, _store, _image_id):
        return outcome

    settings = Settings(
        object_storage_path=str(tmp_path),
        crawl_live_enabled=crawl_live,
        ai_budget_unlimited=True,
    )
    assert (
        await process_next_face_swap(sessions, settings, store, "w1", download=fake_download)
        is True
    )
    db_session.expire_all()
    updated = db_session.get(FaceSwap, fs.id)
    assert updated is not None
    assert updated.status == expected_status
    if expected_code is None:
        assert updated.attempt == 0
        assert updated.available_at > before
    else:
        assert updated.error is not None
        assert updated.error["code"] == expected_code


@pytest.mark.asyncio
async def test_imagegen_keeps_muse_code_on_poll_failure(db_session, tmp_path, monkeypatch) -> None:
    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    store = LocalObjectStore(tmp_path)
    gen = ImageGeneration(
        id=uuid4(),
        job_type="face_swap",
        mode="reference",
        prompt="Swap face",
        repeat=1,
        status="running",
        muse_job_ids=["mj-1"],
        poll_deadline_at=utcnow() + timedelta(minutes=5),
        idempotency_key=str(uuid4()),
    )
    db_session.add(gen)
    db_session.commit()

    from app.imagegen.provider import MockProvider

    async def _fake_job(self, _job_id):
        return {"status": "failed", "error": {"code": "NOT_ACCEPTED", "message": "retry"}}

    monkeypatch.setattr(MockProvider, "job", _fake_job)
    settings = Settings(object_storage_path=str(tmp_path), muse_provider="mock")
    assert await process_image(sessions, settings, store, "w1") is True

    db_session.expire_all()
    updated = db_session.get(ImageGeneration, gen.id)
    assert updated is not None
    assert updated.status == "failed"
    assert updated.error is not None
    assert updated.error.get("muse_code") == "NOT_ACCEPTED", updated.error


@pytest.mark.asyncio
async def test_auto_resend_once_on_not_accepted_and_other_failures(db_session, tmp_path) -> None:
    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    store = LocalObjectStore(tmp_path)

    src = Source(id=uuid4(), domain="resend.example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://resend.example.com/p",
        source_url="https://resend.example.com/p",
        title="Resend Shirt",
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(prod)
    db_session.flush()
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://resend.example.com/p.png",
        storage_key="rk",
    )
    db_session.add(pimg)
    db_session.flush()

    gen1 = ImageGeneration(
        id=uuid4(),
        job_type="face_swap",
        mode="reference",
        prompt="Swap face",
        repeat=1,
        reference_key=json.dumps(["rk", "fk"]),
        status="failed",
        error={"code": "provider_error", "message": "err", "muse_code": "NOT_ACCEPTED"},
        idempotency_key=str(uuid4()),
    )
    db_session.add(gen1)
    db_session.flush()
    fs = FaceSwap(
        id=uuid4(),
        product_id=prod.id,
        product_image_id=pimg.id,
        reference_key="rk",
        face_key="fk",
        face_mime="image/png",
        gemini_prompt="Swap face",
        image_generation_id=gen1.id,
        status="generating",
        muse_resends=0,
    )
    db_session.add(fs)
    db_session.commit()

    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)
    await process_next_face_swap(sessions, settings, store, "w1")

    db_session.expire_all()
    updated = db_session.get(FaceSwap, fs.id)
    assert updated is not None
    assert updated.status == "generating"
    assert updated.muse_resends == 1
    assert updated.image_generation_id != gen1.id

    # Second NOT_ACCEPTED fails permanently
    gen2 = db_session.get(ImageGeneration, updated.image_generation_id)
    assert gen2 is not None
    gen2.status = "failed"
    gen2.error = {"code": "provider_error", "message": "err2", "muse_code": "NOT_ACCEPTED"}
    db_session.commit()

    await process_next_face_swap(sessions, settings, store, "w1")
    db_session.expire_all()
    updated = db_session.get(FaceSwap, fs.id)
    assert updated is not None
    assert updated.status == "failed"
    assert updated.muse_resends == 1


def test_retry_endpoint_both_branches_and_409(db_session, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OBJECT_STORAGE_PATH", str(tmp_path))
    app = create_app()
    app.dependency_overrides[authenticate] = lambda: "test-user"
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    app.dependency_overrides[get_session] = lambda: db_session
    client = TestClient(app)

    src = Source(id=uuid4(), domain="retry.example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://retry.example.com/p",
        source_url="https://retry.example.com/p",
        title="Retry Shirt",
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(prod)
    db_session.flush()
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://retry.example.com/p.png",
        storage_key="rk",
    )
    db_session.add(pimg)
    db_session.flush()

    fs_active = FaceSwap(
        id=uuid4(),
        product_id=prod.id,
        product_image_id=pimg.id,
        reference_key="rk",
        face_key="fk",
        face_mime="image/png",
        status="prompting",
    )
    fs_muse = FaceSwap(
        id=uuid4(),
        product_id=prod.id,
        product_image_id=pimg.id,
        reference_key="rk",
        face_key="fk",
        face_mime="image/png",
        gemini_prompt="Swap face",
        status="failed",
        error={"code": "provider_error", "message": "err"},
    )
    fs_gemini = FaceSwap(
        id=uuid4(),
        product_id=prod.id,
        product_image_id=pimg.id,
        reference_key=None,
        face_key="fk",
        face_mime="image/png",
        gemini_prompt=None,
        status="failed",
        attempt=3,
        error={"code": "disabled", "message": "err"},
    )
    db_session.add_all([fs_active, fs_muse, fs_gemini])
    db_session.commit()

    assert client.post(f"/api/v1/face-swaps/{fs_active.id}/retry").status_code == 409

    r1 = client.post(f"/api/v1/face-swaps/{fs_muse.id}/retry")
    assert r1.status_code == 200
    assert r1.json()["status"] == "generating"
    assert r1.json()["image_generation_id"] is not None
    assert r1.json()["error"] is None

    r2 = client.post(f"/api/v1/face-swaps/{fs_gemini.id}/retry")
    assert r2.status_code == 200
    assert r2.json()["status"] == "prompting"
    assert r2.json()["error"] is None


def test_sync_status_concurrent_sessions_resend_once(db_session) -> None:
    from app.face_swap.worker import sync_status

    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    src = Source(id=uuid4(), domain="race.example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://race.example.com/p",
        source_url="https://race.example.com/p",
        title="Race Shirt",
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(prod)
    db_session.flush()
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://race.example.com/p.png",
        storage_key="rk",
    )
    db_session.add(pimg)
    db_session.flush()
    gen1 = ImageGeneration(
        id=uuid4(),
        job_type="face_swap",
        mode="reference",
        prompt="Swap face",
        repeat=1,
        reference_key=json.dumps(["rk", "fk"]),
        status="failed",
        error={"code": "provider_error", "message": "err", "muse_code": "NOT_ACCEPTED"},
        idempotency_key=str(uuid4()),
    )
    db_session.add(gen1)
    db_session.flush()
    fs = FaceSwap(
        id=uuid4(),
        product_id=prod.id,
        product_image_id=pimg.id,
        reference_key="rk",
        face_key="fk",
        face_mime="image/png",
        gemini_prompt="Swap face",
        image_generation_id=gen1.id,
        status="generating",
        muse_resends=0,
    )
    db_session.add(fs)
    db_session.commit()

    with sessions() as s1, s1.begin():
        r1 = s1.get(FaceSwap, fs.id)
        assert r1 is not None
        sync_status(s1, r1)

    with sessions() as s2, s2.begin():
        r2 = s2.get(FaceSwap, fs.id)
        assert r2 is not None
        sync_status(s2, r2)

    all_gens = list(
        db_session.scalars(select(ImageGeneration).where(ImageGeneration.job_type == "face_swap"))
    )
    assert len(all_gens) == 2
    db_session.expire_all()
    final = db_session.get(FaceSwap, fs.id)
    assert final is not None
    assert final.muse_resends == 1
