from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.jobs.retention import purge_expired
from app.models import (
    CrawlRun,
    MarketProduct,
    ProductImage,
    ProductSnapshot,
    RawDocument,
    Source,
)
from app.schemas.enums import AccessStatus, DataOrigin, DownloadStatus, ExtractionStatus
from app.storage import LocalObjectStore, content_key


def test_retention_purges_expired_blobs_and_preserves_normalized_history(
    db_session: Session, tmp_path: Path
) -> None:
    store = LocalObjectStore(tmp_path / "objects")
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

    source = Source(
        domain="retention-test.example",
        access_status=AccessStatus.PENDING,
        retention_policy={"raw_days": 7, "image_days": 7, "screenshot_days": 7},
    )
    db_session.add(source)
    db_session.flush()

    run = CrawlRun(
        source_id=source.id,
        mode="fixture",
        fixture_set="pawfecthouse",
        levels=["discovery", "detail"],
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(run)
    db_session.flush()

    expired_bytes = b"<html>expired raw</html>"
    active_bytes = b"<html>active raw</html>"
    expired_key = content_key(expired_bytes)
    active_key = content_key(active_bytes)
    store.put(expired_key, expired_bytes)
    store.put(active_key, active_bytes)

    expired_doc = RawDocument(
        source_id=source.id,
        crawl_run_id=run.id,
        url="https://retention-test.example/products/p1",
        document_type="html",
        sha256=expired_key.rsplit("/", 1)[-1],
        storage_key=expired_key,
        data_origin=DataOrigin.FIXTURE,
        captured_at=now - timedelta(days=10),
        retention_until=now - timedelta(days=1),
    )
    active_doc = RawDocument(
        source_id=source.id,
        crawl_run_id=run.id,
        url="https://retention-test.example/products/p2",
        document_type="screenshot",
        sha256=active_key.rsplit("/", 1)[-1],
        storage_key=active_key,
        data_origin=DataOrigin.FIXTURE,
        captured_at=now - timedelta(days=1),
        retention_until=now + timedelta(days=6),
    )
    db_session.add_all([expired_doc, active_doc])

    product = MarketProduct(
        source_id=source.id,
        canonical_url="https://retention-test.example/products/p1",
        source_url="https://retention-test.example/products/p1",
        title="Retention Test Product",
        extraction_status=ExtractionStatus.COMPLETE,
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(product)
    db_session.flush()

    snapshot = ProductSnapshot(
        product_id=product.id,
        crawl_run_id=run.id,
        context_key='["unknown","en-us","USD","unknown"]',
        currency="USD",
        captured_at=now - timedelta(days=10),
    )
    db_session.add(snapshot)

    img_orig = b"orig-image-bytes"
    img_thumb = b"thumb-image-bytes"
    img_orig_key = content_key(img_orig)
    img_thumb_key = content_key(img_thumb)
    store.put(img_orig_key, img_orig)
    store.put(img_thumb_key, img_thumb)

    image = ProductImage(
        product_id=product.id,
        source_url="https://cdn.retention-test.example/p1.png",
        position=1,
        storage_key=img_orig_key,
        thumbnail_ref=img_thumb_key,
        download_status=DownloadStatus.DOWNLOADED,
        captured_at=now - timedelta(days=10),
    )
    db_session.add(image)
    db_session.flush()

    result = purge_expired(db_session, store, now=now)
    assert result.raw_documents_purged == 1
    assert result.images_purged == 1
    assert result.objects_deleted == 3

    db_session.refresh(expired_doc)
    db_session.refresh(active_doc)
    db_session.refresh(image)
    assert expired_doc.storage_key == ""
    assert "purged_at" in expired_doc.retention_metadata
    assert active_doc.storage_key == active_key
    assert image.storage_key is None
    assert image.thumbnail_ref is None

    assert not store.exists(expired_key)
    assert not store.exists(img_orig_key)
    assert not store.exists(img_thumb_key)
    assert store.exists(active_key)

    # Normalized history must never be deleted.
    assert db_session.get(MarketProduct, product.id) is not None
    assert db_session.get(ProductSnapshot, snapshot.id) is not None
