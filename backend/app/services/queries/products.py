"""Product research queries; snapshot provenance is constrained to the product origin."""

import re
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.api.decimal_responses import decimal_response
from app.api.pagination import cursor_scope, paginate
from app.models import (
    Collection,
    CrawlRun,
    MarketProduct,
    PersonalizationConfig,
    ProductCollection,
    ProductImage,
    ProductSnapshot,
    ProductSpec,
    ProductVariant,
    Source,
    SourceEvidence,
)
from app.models import (
    PersonalizationField as FieldRow,
)
from app.models import (
    PersonalizationOption as OptionRow,
)
from app.schemas.api import (
    CollectionItem,
    ImageItem,
    NormalizedPersonalizationField,
    NormalizedPersonalizationOption,
    Page,
    PersonalizationResponse,
    ProductDetail,
    ProductListItem,
    SnapshotItem,
)
from app.schemas.enums import Coverage, ImageRole
from app.schemas.extraction import (
    EvidenceItem,
    ExportCollection,
    ExportQuality,
    ExportSource,
    ExtractedVariant,
    ImageMeta,
    MarketSignals,
    PersonalizationSchema,
    PhysicalSpec,
    ResearchExport,
)


def require_product(session: Session, identity: UUID) -> MarketProduct:
    product = session.get(MarketProduct, identity)
    if product is None:
        raise HTTPException(404, "Product not found")
    return product


def opaque_ref(value: str | None) -> str | None:
    # Stored references are content-addressed keys, never OS paths or arbitrary URLs.
    return value if value and re.fullmatch(r"sha256/[0-9a-f]{2}/[0-9a-f]{64}", value) else None


def image_meta(image: ProductImage) -> ImageMeta:
    return ImageMeta.model_validate(image).model_copy(
        update={
            "storage_key": opaque_ref(image.storage_key),
            "thumbnail_ref": opaque_ref(image.thumbnail_ref),
        }
    )


def product_statement() -> tuple[Select[*tuple[Any, ...]], Any]:
    latest = aliased(ProductSnapshot)
    latest_id = (
        select(ProductSnapshot.id)
        .join(CrawlRun, CrawlRun.id == ProductSnapshot.crawl_run_id)
        .where(
            ProductSnapshot.product_id == MarketProduct.id,
            CrawlRun.source_id == MarketProduct.source_id,
            CrawlRun.data_origin == MarketProduct.data_origin,
        )
        .order_by(ProductSnapshot.captured_at.desc(), ProductSnapshot.id.asc())
        .limit(1)
        .correlate(MarketProduct)
        .scalar_subquery()
    )
    config = aliased(PersonalizationConfig)
    config_id = (
        select(PersonalizationConfig.id)
        .where(PersonalizationConfig.product_id == MarketProduct.id)
        .order_by(PersonalizationConfig.version.desc(), PersonalizationConfig.id.asc())
        .limit(1)
        .correlate(MarketProduct)
        .scalar_subquery()
    )
    hero = aliased(ProductImage)
    hero_id = (
        select(ProductImage.id)
        .where(ProductImage.product_id == MarketProduct.id)
        .order_by(
            case((ProductImage.image_role == ImageRole.HERO, 0), else_=1),
            ProductImage.position.asc().nulls_last(),
            ProductImage.id.asc(),
        )
        .limit(1)
        .correlate(MarketProduct)
        .scalar_subquery()
    )
    statement = (
        select(MarketProduct, Source, ProductSpec, latest, config, hero)
        .join(Source, Source.id == MarketProduct.source_id)
        .outerjoin(ProductSpec, ProductSpec.product_id == MarketProduct.id)
        .outerjoin(latest, latest.id == latest_id)
        .outerjoin(config, config.id == config_id)
        .outerjoin(hero, hero.id == hero_id)
    )
    return statement, latest


def product_card(row: Any) -> ProductListItem:
    product, source, spec, snapshot, config, hero = row[:6]
    return ProductListItem(
        **{
            key: getattr(product, key)
            for key in (
                "id",
                "source_id",
                "canonical_url",
                "source_url",
                "title",
                "thumbnail_url",
                "product_tags",
                "personalization_kind",
                "has_photo_upload",
                "is_prompt_eligible",
                "extraction_status",
                "has_personalization",
                "data_origin",
                "first_seen_at",
                "last_seen_at",
                "merge_conflict",
            )
        },
        source_domain=source.domain,
        hero_image=image_meta(hero) if hero else None,
        product_type=spec.product_type if spec else None,
        material=spec.material if spec else None,
        shape=spec.shape if spec else None,
        latest_market_snapshot=MarketSignals.model_validate(snapshot) if snapshot else None,
        personalization_coverage=config.coverage if config else Coverage.NOT_ATTEMPTED,
    )


@decimal_response
def list_products(
    session: Session, filters: dict[str, Any], sort: str, limit: int, cursor: str | None
) -> Page[ProductListItem]:
    statement, latest = product_statement()
    for name in (
        "source_id",
        "extraction_status",
        "data_origin",
        "has_photo_upload",
        "is_prompt_eligible",
        "personalization_kind",
    ):
        if filters.get(name) is not None:
            statement = statement.where(getattr(MarketProduct, name) == filters[name])
    for name in ("product_type", "material", "shape"):
        if filters.get(name) is not None:
            statement = statement.where(getattr(ProductSpec, name) == filters[name])
    if filters.get("collection_id") is not None:
        statement = statement.where(
            select(ProductCollection.product_id)
            .join(Collection, Collection.id == ProductCollection.collection_id)
            .where(
                ProductCollection.product_id == MarketProduct.id,
                Collection.id == filters["collection_id"],
                Collection.source_id == MarketProduct.source_id,
                Collection.data_origin == MarketProduct.data_origin,
            )
            .exists()
        )
    if filters.get("q") is not None:
        # Treat search text literally, including SQL LIKE wildcard characters.
        escaped = filters["q"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        statement = statement.where(
            or_(
                MarketProduct.title.ilike(f"%{escaped}%", escape="\\"),
                MarketProduct.description_text.ilike(f"%{escaped}%", escape="\\"),
            )
        )
    if filters.get("tag"):
        statement = statement.where(MarketProduct.product_tags.contains([filters["tag"]]))
    if filters.get("has_personalization") is not None:
        value = {"true": True, "false": False, "unknown": None}[filters["has_personalization"]]
        statement = statement.where(MarketProduct.has_personalization.is_(value))
    if filters.get("currency") is not None:
        statement = statement.where(latest.currency == filters["currency"].upper())
    if sort == "price_asc" and filters.get("currency") is None:
        # Every matching latest snapshot must have one compatible, known currency.
        currencies: list[str | None] = list(
            session.execute(
                statement.with_only_columns(latest.currency)
                .where(latest.id.is_not(None))
                .distinct()
            )
            .scalars()
            .all()
        )
        if len(currencies) > 1 or currencies == [None]:
            raise HTTPException(
                422, "price_asc requires a currency filter or one known matching currency"
            )
    key = {
        "last_seen_desc": MarketProduct.last_seen_at,
        "first_seen_desc": MarketProduct.first_seen_at,
        "review_count_desc": latest.review_count,
        "price_asc": latest.price,
        "title_asc": MarketProduct.title,
    }[sort]
    return paginate(
        session,
        statement,
        key,
        MarketProduct.id,
        scope=cursor_scope("products:" + sort, filters),
        limit=limit,
        cursor=cursor,
        descending=sort.endswith("_desc"),
        convert=product_card,
    )


def collection_statement() -> Select[*tuple[Any, ...]]:
    count = (
        select(func.count())
        .select_from(ProductCollection)
        .join(MarketProduct, MarketProduct.id == ProductCollection.product_id)
        .where(
            ProductCollection.collection_id == Collection.id,
            MarketProduct.source_id == Collection.source_id,
            MarketProduct.data_origin == Collection.data_origin,
        )
        .correlate(Collection)
        .scalar_subquery()
    )
    return select(Collection, count)


def collection_item(row: Any) -> CollectionItem:
    collection = row[0]
    return CollectionItem(
        **{
            key: getattr(collection, key)
            for key in (
                "id",
                "source_id",
                "canonical_url",
                "title",
                "data_origin",
                "first_seen_at",
                "last_seen_at",
            )
        },
        product_count=row[1],
    )


def list_collections(
    session: Session,
    source_id: UUID | None,
    data_origin: str | None,
    limit: int,
    cursor: str | None,
) -> Page[CollectionItem]:
    statement = collection_statement()
    if source_id is not None:
        statement = statement.where(Collection.source_id == source_id)
    if data_origin is not None:
        statement = statement.where(Collection.data_origin == data_origin)
    return paginate(
        session,
        statement,
        Collection.last_seen_at,
        Collection.id,
        scope=cursor_scope("collections", [source_id, data_origin]),
        limit=limit,
        cursor=cursor,
        descending=True,
        convert=collection_item,
    )


@decimal_response
def detail(session: Session, identity: UUID) -> ProductDetail:
    statement, _ = product_statement()
    row = session.execute(statement.where(MarketProduct.id == identity)).first()
    if row is None:
        raise HTTPException(404, "Product not found")
    product = row[0]
    collections = session.execute(
        collection_statement()
        .join(ProductCollection, ProductCollection.collection_id == Collection.id)
        .where(
            ProductCollection.product_id == identity,
            Collection.data_origin == product.data_origin,
            Collection.source_id == product.source_id,
        )
        .order_by(Collection.id)
    ).all()
    variants = session.scalars(
        select(ProductVariant)
        .where(ProductVariant.product_id == identity)
        .order_by(ProductVariant.variant_key, ProductVariant.id)
    ).all()
    return ProductDetail(
        **product_card(row).model_dump(),
        **{
            key: getattr(product, key)
            for key in (
                "external_product_id",
                "handle",
                "description_text",
                "vendor",
                "source_product_type",
                "tags",
                "published_at",
                "market_context",
                "missing_fields",
                "parser_version",
                "selector_version",
            )
        },
        description_raw_ref=opaque_ref(product.description_raw_ref),
        diagnostics=product.field_diagnostics,
        collections=[collection_item(item) for item in collections],
        variants=[ExtractedVariant.model_validate(item) for item in variants],
        physical_spec=PhysicalSpec.model_validate(row[2]) if row[2] else None,
        fields=normalized_fields(session, identity),
    )


@decimal_response
def list_snapshots(
    session: Session, identity: UUID, filters: dict[str, Any], limit: int, cursor: str | None
) -> Page[SnapshotItem]:
    product = require_product(session, identity)
    statement = (
        select(ProductSnapshot, CrawlRun.data_origin)
        .join(CrawlRun, CrawlRun.id == ProductSnapshot.crawl_run_id)
        .where(
            ProductSnapshot.product_id == identity,
            CrawlRun.data_origin == product.data_origin,
            CrawlRun.source_id == product.source_id,
        )
    )
    if filters.get("context_key") is not None:
        statement = statement.where(ProductSnapshot.context_key == filters["context_key"])
    for key in ("country", "locale", "variant"):
        if filters.get(key) is not None:
            value = filters[key]
            expression = ProductSnapshot.market_context[key].astext
            if key == "country":
                expression, value = func.upper(expression), value.upper()
            elif key == "locale":
                expression, value = (
                    func.lower(func.replace(expression, "_", "-")),
                    value.lower().replace("_", "-"),
                )
            statement = statement.where(expression == value)
    if filters.get("currency") is not None:
        statement = statement.where(ProductSnapshot.currency == filters["currency"].upper())

    def convert(row: Any) -> SnapshotItem:
        snapshot = row[0]
        return SnapshotItem(
            **MarketSignals.model_validate(snapshot).model_dump(),
            id=snapshot.id,
            product_id=identity,
            context_key=snapshot.context_key,
            data_origin=row[1],
        )

    return paginate(
        session,
        statement,
        ProductSnapshot.captured_at,
        ProductSnapshot.id,
        scope=cursor_scope("snapshots", [identity, filters]),
        limit=limit,
        cursor=cursor,
        descending=True,
        convert=convert,
    )


def list_images(
    session: Session, identity: UUID, limit: int, cursor: str | None
) -> Page[ImageItem]:
    product = require_product(session, identity)
    return paginate(
        session,
        select(ProductImage).where(ProductImage.product_id == identity),
        ProductImage.position,
        ProductImage.id,
        scope=cursor_scope("images", identity),
        limit=limit,
        cursor=cursor,
        convert=lambda row: ImageItem(
            **image_meta(row[0]).model_dump(), data_origin=product.data_origin
        ),
    )


def normalized_fields(session: Session, identity: UUID) -> list[NormalizedPersonalizationField]:
    fields = list(
        session.scalars(
            select(FieldRow).where(FieldRow.product_id == identity).order_by(FieldRow.display_order)
        )
    )
    if not fields:
        return []
    options = list(
        session.scalars(
            select(OptionRow)
            .where(OptionRow.field_id.in_([f.id for f in fields]))
            .order_by(OptionRow.display_order)
        )
    )
    labels = {o.id: o.label for o in options}
    return [
        NormalizedPersonalizationField.model_validate(f).model_copy(
            update={
                "parent_option_label": labels.get(f.parent_option_id)
                if f.parent_option_id
                else None,
                "options": [
                    NormalizedPersonalizationOption.model_validate(o)
                    for o in options
                    if o.field_id == f.id
                ],
            }
        )
        for f in fields
    ]


def latest_personalization(session: Session, identity: UUID) -> PersonalizationResponse:
    product = require_product(session, identity)
    config = session.scalars(
        select(PersonalizationConfig)
        .where(PersonalizationConfig.product_id == identity)
        .order_by(PersonalizationConfig.version.desc(), PersonalizationConfig.id)
        .limit(1)
    ).first()
    schema = None
    if config is not None:
        schema = PersonalizationSchema.model_validate(config.schema).model_copy(
            update={"coverage": config.coverage}
        )
        # Only content-addressed references may leave the API.
        for field in schema.fields:
            if field.options:
                for option in field.options:
                    if not isinstance(option, (str, int)):
                        option.thumbnail_ref = opaque_ref(option.thumbnail_ref)
    return PersonalizationResponse(
        product_id=identity,
        version=config.version if config else None,
        content_hash=config.content_hash if config else None,
        captured_at=config.captured_at if config else None,
        data_origin=product.data_origin,
        personalization=schema,
        fields=normalized_fields(session, identity),
        has_photo_upload=product.has_photo_upload,
        is_prompt_eligible=product.is_prompt_eligible,
        personalization_kind=product.personalization_kind,
    )


def evidence_statement(product: MarketProduct) -> Select[*tuple[Any, ...]]:
    return (
        select(SourceEvidence)
        .join(CrawlRun, CrawlRun.id == SourceEvidence.crawl_run_id)
        .where(
            SourceEvidence.product_id == product.id,
            SourceEvidence.source_id == product.source_id,
            SourceEvidence.data_origin == product.data_origin,
            CrawlRun.source_id == product.source_id,
            CrawlRun.data_origin == product.data_origin,
        )
    )


def list_evidence(
    session: Session, identity: UUID, field_path: str | None, limit: int, cursor: str | None
) -> Page[EvidenceItem]:
    statement = evidence_statement(require_product(session, identity))
    if field_path is not None:
        # Frozen CONTRACTS.md specifies exact matching, without wildcard expansion.
        statement = statement.where(SourceEvidence.field_path == field_path)
    return paginate(
        session,
        statement,
        SourceEvidence.captured_at,
        SourceEvidence.id,
        scope=cursor_scope("evidence", [identity, field_path]),
        limit=limit,
        cursor=cursor,
        descending=True,
        convert=lambda row: EvidenceItem.model_validate(row[0]),
    )


@decimal_response
def research_export(session: Session, identity: UUID) -> ResearchExport:
    product = detail(session, identity)
    all_images = session.scalars(
        select(ProductImage)
        .where(ProductImage.product_id == identity)
        .order_by(ProductImage.position.asc().nulls_last(), ProductImage.id)
    ).all()
    evidence_ids = session.scalars(
        evidence_statement(require_product(session, identity))
        .with_only_columns(SourceEvidence.id)
        .order_by(SourceEvidence.id)
    ).all()
    return ResearchExport(
        product_id=identity,
        source=ExportSource(
            domain=product.source_domain, url=product.source_url, data_origin=product.data_origin
        ),
        title=product.title,
        description_text=product.description_text,
        collections=[
            ExportCollection(id=item.id, title=item.title, canonical_url=item.canonical_url)
            for item in product.collections
        ],
        market_snapshot=product.latest_market_snapshot,
        physical_spec=product.physical_spec,
        images=[image_meta(item) for item in all_images],
        personalization=latest_personalization(session, identity).personalization,
        quality=ExportQuality(
            status=product.extraction_status, missing_fields=product.missing_fields
        ),
        evidence_refs=list(evidence_ids),
    )
