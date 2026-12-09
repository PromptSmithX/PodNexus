"""Retention job: purge expired raw documents, screenshots, and images from ObjectStore."""

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import configure_logging
from app.core.settings import get_settings
from app.db import session_factory
from app.models import MarketProduct, ProductImage, RawDocument, Source, utcnow
from app.schemas.api import DEFAULT_RETENTION_POLICY
from app.storage import LocalObjectStore, ObjectStore


@dataclass(frozen=True, slots=True)
class RetentionResult:
    raw_documents_purged: int
    images_purged: int
    objects_deleted: int


def _parse_retention_until(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed


def _is_image_expired(image: ProductImage, source: Source, now: datetime) -> bool:
    meta_until = _parse_retention_until((image.metadata_json or {}).get("retention_until"))
    if meta_until is not None and meta_until <= now:
        return True
    policy = source.retention_policy or DEFAULT_RETENTION_POLICY
    image_days = policy.get("image_days")
    if isinstance(image_days, int) and image_days >= 0:
        return image.captured_at + timedelta(days=image_days) <= now
    return False


def purge_expired(
    session: Session,
    store: ObjectStore,
    *,
    now: datetime | None = None,
) -> RetentionResult:
    """Purge expired raw/image blobs from ObjectStore and clear storage keys, keeping normalized history."""
    current = now or utcnow()
    candidate_keys: set[str] = set()
    raw_purged = 0
    images_purged = 0

    expired_raw = session.scalars(
        select(RawDocument).where(
            RawDocument.retention_until.is_not(None),
            RawDocument.retention_until <= current,
            RawDocument.storage_key != "",
        )
    ).all()
    for doc in expired_raw:
        if doc.storage_key:
            candidate_keys.add(doc.storage_key)
        doc.storage_key = ""
        doc.retention_metadata = {
            **(doc.retention_metadata or {}),
            "purged_at": current.isoformat(),
        }
        raw_purged += 1

    stored_images = session.execute(
        select(ProductImage, Source)
        .join(MarketProduct, MarketProduct.id == ProductImage.product_id)
        .join(Source, Source.id == MarketProduct.source_id)
        .where(
            (ProductImage.storage_key.is_not(None))
            | (ProductImage.thumbnail_ref.is_not(None))
        )
    ).all()
    for image, source in stored_images:
        if not _is_image_expired(image, source, current):
            continue
        if image.storage_key:
            candidate_keys.add(image.storage_key)
            image.storage_key = None
        if image.thumbnail_ref:
            candidate_keys.add(image.thumbnail_ref)
            image.thumbnail_ref = None
        image.metadata_json = {
            **(image.metadata_json or {}),
            "purged_at": current.isoformat(),
        }
        images_purged += 1

    session.flush()

    objects_deleted = 0
    for key in sorted(candidate_keys):
        still_referenced = (
            session.scalar(
                select(RawDocument.id).where(RawDocument.storage_key == key).limit(1)
            )
            is not None
            or session.scalar(
                select(ProductImage.id)
                .where((ProductImage.storage_key == key) | (ProductImage.thumbnail_ref == key))
                .limit(1)
            )
            is not None
        )
        if not still_referenced and store.exists(key):
            store.delete(key)
            objects_deleted += 1

    return RetentionResult(
        raw_documents_purged=raw_purged,
        images_purged=images_purged,
        objects_deleted=objects_deleted,
    )


def main(argv: list[str] | None = None) -> None:
    argparse.ArgumentParser(description="Purge expired raw documents and images").parse_args(argv)
    configure_logging()
    settings = get_settings()
    store = LocalObjectStore(settings.object_storage_path)
    sessions = session_factory()
    with sessions() as session, session.begin():
        result = purge_expired(session, store)
    structlog.get_logger().info(
        "retention_purge_finished",
        raw_documents_purged=result.raw_documents_purged,
        images_purged=result.images_purged,
        objects_deleted=result.objects_deleted,
    )
    print(
        json.dumps(
            {
                "raw_documents_purged": result.raw_documents_purged,
                "images_purged": result.images_purged,
                "objects_deleted": result.objects_deleted,
            }
        )
    )


if __name__ == "__main__":
    main()
