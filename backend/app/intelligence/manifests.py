"""Immutable, sanitized input bundles stored in the existing object store.

The public manifest retains the frozen DTO. Its input hash addresses a canonical
bundle containing that DTO and pinned observed inputs, so mutable crawl spec rows
can never change an old opportunity or its analysis.
"""

import hashlib
import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from sqlalchemy import select, true
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.models import (
    AnalysisInputManifest,
    CollectionObservation,
    CrawlRun,
    MarketProduct,
    PersonalizationConfig,
    ProductImage,
    ProductSnapshot,
    ProductSpec,
    Source,
    SourceEvidence,
)
from app.schemas.enums import DataOrigin, DownloadStatus, ImageRole
from app.schemas.extraction import FieldDiagnostic, MarketContext, PhysicalSpec
from app.schemas.intelligence import AnalysisInputManifestV1, ManifestImageV1
from app.storage import LocalObjectStore, ObjectStore

SPEC_FIELDS = (
    "product_type",
    "material",
    "shape",
    "shape_mode",
    "width_mm",
    "height_mm",
    "diameter_mm",
    "thickness_mm",
    "print_technology",
    "print_sides",
    "has_hanging_hole",
    "is_faux_3d",
)


def canonical(value: object) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
        allow_nan=False,
    ).encode()


def store_factory() -> ObjectStore:
    return LocalObjectStore(get_settings().object_storage_path)


def bundle_key(digest: str) -> str:
    return f"sha256/{digest[:2]}/{digest}"


def load_bundle(row: AnalysisInputManifest, store: ObjectStore | None = None) -> dict[str, Any]:
    raw = (store or store_factory()).get(bundle_key(row.input_hash))
    if hashlib.sha256(raw).hexdigest() != row.input_hash:
        raise ValueError("manifest_content_mismatch")
    result: dict[str, Any] = json.loads(raw)
    if result["manifest"] != row.manifest:
        raise ValueError("manifest_content_mismatch")
    return result


def safe_title(title: str | None) -> str | None:
    # Titles can be untrusted marketing text, but never a source of contact PII.
    if title is None:
        return None
    return re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\+?\d[\d ()-]{8,}\d", "[REDACTED]", title)[:500]


def image_allowed(image: ProductImage, source: Source, origin: DataOrigin) -> bool:
    if image.metadata_json.get("outbound_ai_allowed") is False:
        return False
    if image.metadata_json.get("user_uploaded") or image.metadata_json.get("contains_pii"):
        return False
    if image.download_status != DownloadStatus.DOWNLOADED or not image.storage_key:
        return False
    if origin == DataOrigin.FIXTURE:
        return True
    hosts = source.config.get("image_cdn_hosts", []) + source.config.get("allowed_hosts", [])
    # Stored assets have passed download policy; explicit revocation still wins.
    return (
        source.permission_scope.get("images") is not False
        and urlsplit(image.source_url).hostname in hosts
    )


def latest_snapshot(
    session: Session,
    product: MarketProduct,
    cutoff: datetime | None = None,
    market: str | None = None,
) -> ProductSnapshot | None:
    query = (
        select(ProductSnapshot)
        .join(CrawlRun)
        .where(
            ProductSnapshot.product_id == product.id,
            CrawlRun.source_id == product.source_id,
            CrawlRun.data_origin == product.data_origin,
        )
    )
    if cutoff is not None:
        query = query.where(ProductSnapshot.captured_at <= cutoff)
    # Owner decision 2026-12-10: sources are US storefronts; no market filtering of snapshots.
    del market
    return session.scalar(
        query.order_by(ProductSnapshot.captured_at.desc(), ProductSnapshot.id.asc()).limit(1)
    )


def build_manifest(
    session: Session,
    product_id: UUID,
    *,
    policy_version: str,
    cutoff: datetime | None = None,
    market: str | None = None,
    store: ObjectStore | None = None,
) -> UUID:
    product = session.get(MarketProduct, product_id)
    if product is None:
        raise LookupError("product_not_found")
    source = session.get(Source, product.source_id)
    assert source is not None
    snapshot = latest_snapshot(session, product, cutoff, market)
    # Default cutoff pins all observations to the chosen snapshot's time.
    effective_cutoff = cutoff or (snapshot.captured_at if snapshot else product.last_seen_at)
    config_query = select(PersonalizationConfig).where(
        PersonalizationConfig.product_id == product_id
    )
    if cutoff is not None:
        config_query = config_query.where(PersonalizationConfig.captured_at <= cutoff)
    config = session.scalar(
        config_query.order_by(
            PersonalizationConfig.captured_at.desc(), PersonalizationConfig.id.asc()
        ).limit(1)
    )
    evidence = list(
        session.scalars(
            select(SourceEvidence)
            .where(
                SourceEvidence.product_id == product_id,
                SourceEvidence.source_id == product.source_id,
                SourceEvidence.data_origin == product.data_origin,
                SourceEvidence.captured_at <= cutoff if cutoff is not None else true(),
            )
            .order_by(SourceEvidence.id)
        )
    )
    evidence_ids = [
        e.id
        for e in evidence
        if not any(
            token in (e.field_path or "").lower()
            for token in ("review_text", "customer", "email", "photo_upload")
        )
    ]
    diagnostics: list[FieldDiagnostic] = []
    images = list(
        session.scalars(
            select(ProductImage).where(
                ProductImage.product_id == product_id,
                ProductImage.captured_at <= cutoff if cutoff is not None else true(),
                ProductImage.image_role.in_(
                    [
                        ImageRole.HERO,
                        ImageRole.PHYSICAL_DETAIL,
                        ImageRole.LIFESTYLE,
                        ImageRole.SIZE_CHART,
                        ImageRole.CUSTOMIZATION_EXAMPLE,
                        ImageRole.UNKNOWN,
                    ]
                ),
            )
        )
    )
    # Downloaded images first: a larger photo whose bytes were never fetched is useless to the
    # vision model and would push a usable one out of the 4-photo budget.
    images.sort(
        key=lambda i: (
            not (i.storage_key and image_allowed(i, source, product.data_origin)),
            i.image_role != ImageRole.HERO,
            -((i.width or 0) * (i.height or 0)),
            i.position or 0,
            str(i.id),
        )
    )
    selected: list[ManifestImageV1] = []
    seen: set[str] = set()
    # Up to 4 product photos plus up to 8 personalization option thumbnails, so the vision
    # model can see which part of the design each option changes.
    photos = thumbs = 0
    for image in images:
        is_thumb = image.image_role == ImageRole.CUSTOMIZATION_EXAMPLE
        if (is_thumb and thumbs >= 8) or (not is_thumb and photos >= 4):
            continue
        # The same photo served at another size (?width=400) has other bytes: both the
        # content hash and the URL without its query must be new.
        keys = {image.source_url.split("?")[0], *([image.sha256] if image.sha256 else [])}
        if keys & seen:
            continue
        seen |= keys
        allowed = image_allowed(image, source, product.data_origin)
        digest = (
            hashlib.sha256(image.storage_key.encode()).hexdigest()
            if allowed and image.storage_key
            else None
        )
        selected.append(
            ManifestImageV1(
                image_id=image.id,
                role=image.image_role,
                content_key_hash=digest,
                width=image.width,
                height=image.height,
                label=(image.alt_text or None) if is_thumb else None,
            )
        )
        if digest is None:
            diagnostics.append(
                FieldDiagnostic(
                    field=f"images.{image.id}",
                    code="metadata_only",
                    message="Image bytes unavailable or not permitted for analysis",
                )
            )
        if is_thumb:
            thumbs += 1
        else:
            photos += 1
    if not selected:
        diagnostics.append(
            FieldDiagnostic(field="images", code="missing_image", message="No informative images")
        )
    if snapshot is None:
        diagnostics.append(
            FieldDiagnostic(
                field="snapshot", code="missing_snapshot", message="No compatible snapshot"
            )
        )
    spec = session.scalar(select(ProductSpec).where(ProductSpec.product_id == product_id))
    pinned_spec = (
        PhysicalSpec.model_validate(spec).model_copy(
            update={"description_raw": None, "specification_raw": None}
        )
        if spec is not None
        else None
    )
    pinned_market_context = (
        MarketContext.model_validate(snapshot.market_context)
        if snapshot is not None and snapshot.market_context
        else None
    )
    manifest = AnalysisInputManifestV1(
        product_id=product_id,
        snapshot_id=snapshot.id if snapshot else None,
        snapshot_captured_at=snapshot.captured_at if snapshot else None,
        personalization_config_id=config.id if config else None,
        personalization_hash=config.content_hash if config else None,
        evidence_ids=evidence_ids,
        images=selected,
        data_origin=product.data_origin,
        policy_version=policy_version,
        diagnostics=diagnostics,
        physical_spec=pinned_spec,
        market_context=pinned_market_context,
    )
    observed = {field: getattr(spec, field) for field in SPEC_FIELDS} if spec else {}
    observed_basis = {
        key: val.get("observation")
        for key, val in (spec.field_evidence if spec else {}).items()
        if isinstance(val, dict)
    }
    previous = None
    if snapshot:
        previous = session.scalar(
            select(ProductSnapshot)
            .join(CrawlRun)
            .where(
                ProductSnapshot.product_id == product_id,
                ProductSnapshot.context_key == snapshot.context_key,
                ProductSnapshot.currency == snapshot.currency,
                ProductSnapshot.rating_scope == snapshot.rating_scope,
                ProductSnapshot.captured_at < snapshot.captured_at,
                CrawlRun.data_origin == product.data_origin,
                CrawlRun.source_id == product.source_id,
            )
            .order_by(ProductSnapshot.captured_at.desc(), ProductSnapshot.id.asc())
            .limit(1)
        )
    observation = session.scalar(
        select(CollectionObservation)
        .join(CrawlRun)
        .where(
            CollectionObservation.product_id == product_id,
            CollectionObservation.captured_at <= effective_cutoff,
            CrawlRun.data_origin == product.data_origin,
            CrawlRun.source_id == product.source_id,
            CollectionObservation.sort_order.is_not(None),
        )
        .order_by(CollectionObservation.captured_at.desc(), CollectionObservation.id.asc())
        .limit(1)
    )

    def snapshot_data(item: ProductSnapshot | None) -> dict[str, Any] | None:
        if item is None:
            return None
        signals = [
            {
                k: signal.get(k)
                for k in (
                    "type",
                    "lower_bound",
                    "period_days",
                    "scope",
                    "verification",
                    "evidence_id",
                )
            }
            for signal in item.sales_signals
        ]
        for signal, original in zip(signals, item.sales_signals, strict=True):
            signal["raw_text"] = safe_title(original.get("raw_text")) or ""
        return {
            "id": str(item.id),
            "captured_at": item.captured_at.isoformat(),
            "price": item.price,
            "currency": item.currency,
            "context_key": item.context_key,
            "market_context": item.market_context,
            "review_count": item.review_count,
            "rating_scope": item.rating_scope.value,
            "sales_signals": signals,
            "evidence_ids": [str(e) for e in item.evidence_ids if UUID(str(e)) in evidence_ids],
        }

    bundle: dict[str, Any] = {
        "manifest": manifest.model_dump(mode="json"),
        "title": safe_title(product.title),
        "product_tags": [
            tag for tag in (safe_title(str(t)) for t in (product.product_tags or [])) if tag
        ],
        "source_id": str(source.id),
        "source_domain": source.domain,
        "source_url": product.source_url,
        "observed": observed,
        "observed_basis": observed_basis,
        "snapshot": snapshot_data(snapshot),
        "previous_snapshot": snapshot_data(previous),
        "personalization": {
            "has_personalization": config.schema.get("has_personalization"),
            "mechanisms": sorted(
                {
                    str(f.get("type"))
                    for f in config.schema.get("fields", [])
                    if isinstance(f, dict) and f.get("type")
                }
            ),
        }
        if config
        else None,
        "collection": {
            "id": str(observation.id),
            "position": observation.position,
            "sort_order": observation.sort_order,
            "context_key": observation.context_key,
            "market_context": observation.market_context,
        }
        if observation
        else None,
        "evidence_quality": len(evidence_ids) / len(evidence) if evidence else None,
        "age_days": max(
            0,
            (
                (cutoff or max(product.last_seen_at, snapshot.captured_at)) - snapshot.captured_at
            ).total_seconds()
            / 86400,
        )
        if snapshot
        else None,
    }
    # Freeze cohort denominators inside the content-addressed bundle. A later
    # candidate query or new product cannot change an existing score's inputs.
    from app.intelligence.scoring import comparable_group, raw_components

    own_raw = raw_components(bundle)
    maxima = {name: own_raw[name][0] or 0 for name in ("purchase_claim", "review_growth")}
    peer_ids = []
    if snapshot:
        for peer_product in session.scalars(
            select(MarketProduct)
            .where(
                MarketProduct.source_id == product.source_id,
                MarketProduct.data_origin == product.data_origin,
                MarketProduct.id != product_id,
            )
            .order_by(MarketProduct.id)
        ):
            peer_snapshot = latest_snapshot(
                session, peer_product, cutoff or snapshot.captured_at, market
            )
            peer_spec = session.scalar(
                select(ProductSpec).where(ProductSpec.product_id == peer_product.id)
            )
            if peer_snapshot is None:
                continue
            peer_prior = session.scalar(
                select(ProductSnapshot)
                .join(CrawlRun)
                .where(
                    ProductSnapshot.product_id == peer_product.id,
                    ProductSnapshot.context_key == peer_snapshot.context_key,
                    ProductSnapshot.currency == peer_snapshot.currency,
                    ProductSnapshot.rating_scope == peer_snapshot.rating_scope,
                    ProductSnapshot.captured_at < peer_snapshot.captured_at,
                    CrawlRun.data_origin == product.data_origin,
                    CrawlRun.source_id == product.source_id,
                )
                .order_by(ProductSnapshot.captured_at.desc(), ProductSnapshot.id.asc())
                .limit(1)
            )
            peer_bundle = bundle | {
                "observed": {"product_type": peer_spec.product_type if peer_spec else None},
                "snapshot": snapshot_data(peer_snapshot),
                "previous_snapshot": snapshot_data(peer_prior),
            }
            if comparable_group(peer_bundle) != comparable_group(bundle):
                continue
            peer_ids.append(str(peer_snapshot.id))
            peer_raw = raw_components(peer_bundle)
            for name in maxima:
                maxima[name] = max(maxima[name], peer_raw[name][0] or 0)
    bundle["normalization_maxima"] = {name: str(value) for name, value in maxima.items()}
    bundle["normalization_peer_snapshot_ids"] = peer_ids
    raw = canonical(bundle)
    digest = hashlib.sha256(raw).hexdigest()
    (store or store_factory()).put(bundle_key(digest), raw)
    session.execute(
        insert(AnalysisInputManifest)
        .values(
            id=uuid4(),
            product_id=product_id,
            snapshot_id=manifest.snapshot_id,
            personalization_config_id=manifest.personalization_config_id,
            data_origin=product.data_origin,
            policy_version=policy_version,
            input_hash=digest,
            manifest=manifest.model_dump(mode="json"),
        )
        .on_conflict_do_nothing(index_elements=["input_hash", "policy_version"])
    )
    identity = session.scalar(
        select(AnalysisInputManifest.id).where(
            AnalysisInputManifest.input_hash == digest,
            AnalysisInputManifest.policy_version == policy_version,
        )
    )
    assert identity is not None
    return identity
