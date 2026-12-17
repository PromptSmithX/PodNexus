"""Transactional catalog writes. No method commits the caller's transaction."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.crawlers.base.access import AccessGate, SourcePolicy
from app.crawlers.base.errors import PolicyBlocked
from app.crawlers.base.fetcher import FetchResult
from app.crawlers.pipeline.normalize import canonical_url, content_hash
from app.models import (
    Collection,
    CollectionObservation,
    CrawlRun,
    MarketProduct,
    PersonalizationConfig,
    ProductCollection,
    ProductImage,
    ProductSnapshot,
    ProductSpec,
    ProductVariant,
    RawDocument,
    Source,
    SourceEvidence,
    utcnow,
)
from app.models import (
    PersonalizationField as FieldRow,
)
from app.models import (
    PersonalizationOption as OptionRow,
)
from app.personalization import clean_schema
from app.schemas.api import DEFAULT_RETENTION_POLICY, RetentionPolicy
from app.schemas.enums import Coverage, CrawlLevel, ExtractionStatus
from app.schemas.extraction import (
    DiscoveredProduct,
    EvidenceItem,
    ExtractedProduct,
    MarketSignals,
    PersonalizationOption,
    PersonalizationResult,
    PersonalizationSchema,
    context_key,
)
from app.storage import ObjectStore, content_key


class IdentityConflict(ValueError):
    """The ambiguity has been flagged; caller must commit those diagnostics."""


def diagnostic(product: MarketProduct, field: str, code: str, message: str) -> None:
    item = {"field": field, "code": code, "message": message, "selector_or_json_path": None}
    if item not in product.field_diagnostics:
        product.field_diagnostics = [*product.field_diagnostics, item]


def merge_non_null(row: Any, values: dict[str, Any], product: MarketProduct) -> None:
    for field, value in values.items():
        if value is None and getattr(row, field) is not None:
            diagnostic(
                product,
                field,
                "null_preserved",
                "Kept the previous observed value after a missing parse",
            )
        elif value is not None:
            setattr(row, field, value)


class CatalogRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def source(self, domain: str, **values: Any) -> Source:
        statement = insert(Source).values(domain=domain.lower(), **values)
        self.session.execute(
            statement.on_conflict_do_update(index_elements=[Source.domain], set_=values)
            if values
            else statement.on_conflict_do_nothing(index_elements=[Source.domain])
        )
        return self.session.scalars(select(Source).where(Source.domain == domain.lower())).one()

    def collection(
        self,
        run: CrawlRun,
        url: str,
        *,
        title: str | None = None,
        captured_at: datetime | None = None,
    ) -> Collection:
        now = captured_at or utcnow()
        existing = self.session.scalars(
            select(Collection)
            .where(
                Collection.source_id == run.source_id,
                Collection.canonical_url == canonical_url(url),
            )
            .with_for_update()
        ).one_or_none()
        if existing is not None and existing.data_origin != run.data_origin:
            raise IdentityConflict("collection origin differs from run")
        statement = insert(Collection).values(
            source_id=run.source_id,
            canonical_url=canonical_url(url),
            title=title,
            data_origin=run.data_origin,
            first_seen_at=now,
            last_seen_at=now,
        )
        self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[Collection.source_id, Collection.canonical_url],
                set_={
                    "last_seen_at": now,
                    "title": func.coalesce(statement.excluded.title, Collection.title),
                },
            )
        )
        row = self.session.scalars(
            select(Collection).where(
                Collection.source_id == run.source_id,
                Collection.canonical_url == canonical_url(url),
            )
        ).one()
        if row.data_origin != run.data_origin:
            raise IdentityConflict("collection origin differs from run")
        return row

    def identity(
        self, run: CrawlRun, data: DiscoveredProduct | ExtractedProduct, captured_at: datetime
    ) -> tuple[MarketProduct, bool]:
        # Serialize creation too: row locks alone cannot lock an absent identity.
        self.session.execute(select(Source.id).where(Source.id == run.source_id).with_for_update())
        url = canonical_url(data.canonical_url or data.source_url)
        condition = MarketProduct.canonical_url == url
        if data.external_product_id is not None:
            condition = or_(
                condition, MarketProduct.external_product_id == data.external_product_id
            )
        rows = list(
            self.session.scalars(
                select(MarketProduct)
                .where(MarketProduct.source_id == run.source_id, condition)
                .order_by(MarketProduct.id)
                .with_for_update()
            )
        )
        conflicting = len(rows) > 1 or any(
            row.data_origin != run.data_origin
            or (
                row.canonical_url == url
                and row.external_product_id is not None
                and data.external_product_id is not None
                and row.external_product_id != data.external_product_id
            )
            for row in rows
        )
        if conflicting:
            for row in rows:
                row.merge_conflict = True
                diagnostic(
                    row,
                    "identity",
                    "identity_conflict",
                    "External ID, canonical URL or data origin resolves ambiguously; manual resolution required",
                )
            self.session.flush()
            raise IdentityConflict("ambiguous product identity")
        created = not rows
        if created:
            product = MarketProduct(
                source_id=run.source_id,
                canonical_url=url,
                source_url=canonical_url(data.source_url),
                data_origin=run.data_origin,
                extraction_status=ExtractionStatus.DISCOVERED,
                first_seen_at=captured_at,
                last_seen_at=captured_at,
                field_diagnostics=[],
            )
            self.session.add(product)
        else:
            product = rows[0]
        identity_values = {"external_product_id": data.external_product_id, "title": data.title}
        if (
            isinstance(data, DiscoveredProduct)
            and product.extraction_status == ExtractionStatus.COMPLETE
            and product.title is not None
        ):
            identity_values.pop("title")
        merge_non_null(product, identity_values, product)
        product.canonical_url = url
        product.last_seen_at = max(product.last_seen_at, captured_at)
        self.session.flush()
        return product, created

    def evidence(
        self,
        run: CrawlRun,
        items: list[EvidenceItem],
        product_id: UUID | None = None,
        raw_document_id: UUID | None = None,
        *,
        excerpt_limit: int = 2000,
    ) -> None:
        for item in items:
            if (
                item.source_id != run.source_id
                or item.crawl_run_id != run.id
                or item.data_origin != run.data_origin
                or (item.product_id is not None and item.product_id != product_id)
            ):
                raise ValueError("evidence provenance differs from run")
            saved = self.session.get(SourceEvidence, item.id)
            if saved is not None and (
                saved.source_id != run.source_id
                or saved.crawl_run_id != run.id
                or saved.data_origin != run.data_origin
                or saved.product_id != product_id
            ):
                raise ValueError("evidence UUID already belongs to a different observation")
            values = item.model_dump(mode="python")
            values["product_id"] = product_id
            values["raw_document_id"] = raw_document_id
            if raw_document_id is not None:
                raw = self.session.get(RawDocument, raw_document_id)
                if raw is None or raw.url != canonical_url(item.url):
                    values["raw_document_id"] = None
            if item.raw_excerpt is not None:
                values["raw_excerpt"] = item.raw_excerpt[: min(excerpt_limit, 2000)]
            self.session.execute(
                insert(SourceEvidence)
                .values(**values)
                .on_conflict_do_nothing(index_elements=[SourceEvidence.id])
            )

    def validate_references(self, product: MarketProduct, value: Any) -> None:
        """Reject dangling and cross-product provenance, including JSON-only references."""
        references: set[UUID] = set()

        def collect(item: Any) -> None:
            if isinstance(item, dict):
                for key, nested in item.items():
                    if key == "evidence_ids":
                        references.update(UUID(str(ref)) for ref in nested)
                    elif key == "evidence_id" and nested is not None:
                        references.add(UUID(str(nested)))
                    else:
                        collect(nested)
            elif isinstance(item, list):
                for nested in item:
                    collect(nested)

        collect(value)
        if references:
            valid = set(
                self.session.scalars(
                    select(SourceEvidence.id).where(
                        SourceEvidence.id.in_(references),
                        SourceEvidence.source_id == product.source_id,
                        SourceEvidence.product_id == product.id,
                        SourceEvidence.data_origin == product.data_origin,
                    )
                )
            )
            if valid != references:
                raise ValueError("evidence references are missing or belong to another product")

    def discovery(
        self, run: CrawlRun, collection: Collection, data: DiscoveredProduct, *, page: int = 1
    ) -> tuple[MarketProduct, bool, bool]:
        if data.data_origin != run.data_origin:
            raise ValueError("product provenance differs from run")
        if data.captured_at is None:
            raise ValueError("discovery capture time is required")
        product, created = self.identity(run, data, data.captured_at)
        if data.thumbnail_url and not product.thumbnail_url:
            product.thumbnail_url = data.thumbnail_url
        statement = insert(ProductCollection).values(
            product_id=product.id,
            collection_id=collection.id,
            first_seen_at=data.captured_at,
            last_seen_at=data.captured_at,
        )
        self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[ProductCollection.product_id, ProductCollection.collection_id],
                set_={"last_seen_at": data.captured_at},
            )
        )
        values = dict(
            product_id=product.id,
            collection_id=collection.id,
            crawl_run_id=run.id,
            position=data.position,
            page=data.page or page,
            cursor=data.cursor,
            sort_order=data.sort_order,
            context_key=context_key(data.market_context),
            market_context=data.market_context.model_dump(mode="json"),
            badges=data.badges,
            captured_at=data.captured_at,
        )
        statement_obs = insert(CollectionObservation).values(**values)
        inserted = (
            self.session.execute(
                statement_obs.on_conflict_do_nothing(
                    constraint="uq_observation_run_collection_product_page"
                ).returning(CollectionObservation.id)
            ).scalar_one_or_none()
            is not None
        )
        if not inserted:
            self.session.execute(
                statement_obs.on_conflict_do_update(
                    constraint="uq_observation_run_collection_product_page",
                    set_={
                        key: value
                        for key, value in values.items()
                        if key not in {"product_id", "collection_id", "crawl_run_id", "page"}
                    },
                )
            )
        self.evidence(run, data.evidence, product.id)
        self.snapshot(
            run,
            product,
            MarketSignals(
                price=data.price,
                currency=data.currency,
                badges=data.badges,
                captured_at=data.captured_at,
                market_context=data.market_context,
                evidence_ids=[item.id for item in data.evidence],
            ),
        )
        if data.thumbnail_url:
            self.session.execute(
                insert(ProductImage)
                .values(
                    product_id=product.id,
                    source_url=data.thumbnail_url,
                    captured_at=data.captured_at,
                )
                .on_conflict_do_nothing(
                    index_elements=[ProductImage.product_id, ProductImage.source_url]
                )
            )
        return product, created, inserted

    def snapshot(self, run: CrawlRun, product: MarketProduct, signals: MarketSignals) -> None:
        if signals.captured_at is None:
            raise ValueError("snapshot capture time is required")
        values = signals.model_dump(
            mode="python",
            exclude={"crawl_run_id", "evidence_ids", "sales_signals", "market_context"},
        )
        values.update(
            product_id=product.id,
            crawl_run_id=run.id,
            context_key=context_key(signals.market_context),
            market_context=signals.market_context.model_dump(mode="json"),
            evidence_ids=[str(item) for item in signals.evidence_ids],
            sales_signals=[item.model_dump(mode="json") for item in signals.sales_signals],
        )
        previous = self.session.scalars(
            select(ProductSnapshot).where(
                ProductSnapshot.product_id == product.id,
                ProductSnapshot.crawl_run_id == run.id,
                ProductSnapshot.context_key == context_key(signals.market_context),
            )
        ).one_or_none()
        if previous is not None:
            values["evidence_ids"] = list(
                dict.fromkeys([*previous.evidence_ids, *values["evidence_ids"]])
            )
            for field, value in values.items():
                if value is None and getattr(previous, field) is not None:
                    diagnostic(
                        product,
                        f"market_signals.{field}",
                        "null_preserved",
                        "Kept the previous observed snapshot value",
                    )
        stmt = insert(ProductSnapshot).values(**values)
        updates = {
            key: func.coalesce(getattr(stmt.excluded, key), getattr(ProductSnapshot, key))
            for key in values
            if key not in {"product_id", "crawl_run_id", "context_key"}
        }
        # A discovery retry must not erase detail claims/evidence with an empty list.
        for key in ("badges", "sales_signals", "evidence_ids"):
            if not values[key]:
                updates.pop(key)
        self.session.execute(
            stmt.on_conflict_do_update(
                index_elements=[
                    ProductSnapshot.product_id,
                    ProductSnapshot.crawl_run_id,
                    ProductSnapshot.context_key,
                ],
                set_=updates,
            )
        )

    def detail(
        self,
        run: CrawlRun,
        data: ExtractedProduct,
        *,
        captured_at: datetime,
        raw_document_id: UUID | None = None,
        excerpt_limit: int = 2000,
        allow_raw: bool = False,
    ) -> MarketProduct:
        if data.data_origin != run.data_origin:
            raise ValueError("product provenance differs from run")
        product, _ = self.identity(run, data, captured_at)
        values = data.model_dump(
            mode="python",
            include={
                "handle",
                "title",
                "description_text",
                "vendor",
                "source_product_type",
                "tags",
                "thumbnail_url",
                "published_at",
                "has_personalization",
                "parser_version",
                "selector_version",
            },
        )
        merge_non_null(product, values, product)
        if data.product_tags or data.tags:
            product.product_tags = list(dict.fromkeys(data.product_tags or data.tags or []))
        product.market_context = data.market_context.model_dump(mode="json")
        product.missing_fields = data.missing_fields
        for item in data.diagnostics:
            diagnostic(product, item.field, item.code, item.message)
        rank = {
            ExtractionStatus.FAILED: 0,
            ExtractionStatus.DISCOVERED: 1,
            ExtractionStatus.PARTIAL: 2,
            ExtractionStatus.COMPLETE: 3,
        }
        if rank[data.extraction_status] > rank[product.extraction_status]:
            product.extraction_status = data.extraction_status
        self.evidence(run, data.evidence, product.id, raw_document_id, excerpt_limit=excerpt_limit)
        self.validate_references(product, data.model_dump(mode="json"))
        if allow_raw and raw_document_id is not None:
            document = self.session.get(RawDocument, raw_document_id)
            if document is not None and data.description_raw is not None:
                product.description_raw_ref = document.storage_key
        if data.market_signals:
            self.snapshot(run, product, data.market_signals)
        for variant in data.variants:
            key = variant.external_variant_id or (
                content_hash(variant.options) if variant.options else variant.variant_key
            )
            if not key:
                raise ValueError("variant has no stable identity")
            row = self.session.scalars(
                select(ProductVariant).where(
                    ProductVariant.product_id == product.id, ProductVariant.variant_key == key
                )
            ).one_or_none()
            if row is None:
                row = ProductVariant(product_id=product.id, variant_key=key)
                self.session.add(row)
            values = variant.model_dump(
                mode="python", exclude={"variant_key", "evidence_ids", "options"}
            )
            values.update(
                options=variant.options, evidence_ids=[str(item) for item in variant.evidence_ids]
            )
            merge_non_null(row, values, product)
        for image in data.images:
            row_image = self.session.scalars(
                select(ProductImage).where(
                    ProductImage.product_id == product.id,
                    ProductImage.source_url == image.source_url,
                )
            ).one_or_none()
            if row_image is None:
                row_image = ProductImage(product_id=product.id, source_url=image.source_url)
                self.session.add(row_image)
            values = image.model_dump(mode="python", exclude={"id", "product_id"})
            # Storage references are exclusively generated by our ObjectStore pipeline.
            for key_name in ("storage_key", "thumbnail_ref", "sha256", "phash", "download_status"):
                values.pop(key_name)
            values["captured_at"] = image.captured_at or captured_at
            merge_non_null(row_image, values, product)
        if data.physical_spec:
            spec = self.session.scalars(
                select(ProductSpec).where(ProductSpec.product_id == product.id)
            ).one_or_none()
            if spec is None:
                spec = ProductSpec(product_id=product.id)
                self.session.add(spec)
            values = data.physical_spec.model_dump(
                mode="python", exclude={"field_evidence", "size_variants"}
            )
            values.update(
                field_evidence={
                    key: value.model_dump(mode="json")
                    for key, value in data.physical_spec.field_evidence.items()
                },
                size_variants=[
                    item.model_dump(mode="json") for item in data.physical_spec.size_variants
                ],
                parser_version=data.parser_version,
            )
            supported_fields = {item.field_path for item in data.evidence}
            for field in (
                "product_type",
                "material",
                "shape",
                "width_mm",
                "height_mm",
                "diameter_mm",
                "thickness_mm",
                "print_technology",
                "print_sides",
                "has_hanging_hole",
                "is_faux_3d",
            ):
                field_proof = data.physical_spec.field_evidence.get(field)
                if (
                    values[field] is not None
                    and not (field_proof and field_proof.evidence_ids)
                    and f"physical_spec.{field}" not in supported_fields
                ):
                    values[field] = None
                    diagnostic(
                        product,
                        f"physical_spec.{field}",
                        "missing_evidence",
                        "Physical value omitted because no field evidence was supplied",
                    )
            values["field_evidence"] = {**(spec.field_evidence or {}), **values["field_evidence"]}
            if not allow_raw:
                values.pop("description_raw")
                values.pop("specification_raw")
            merge_non_null(spec, values, product)
        if data.personalization:
            self.personalization(product, data.personalization, captured_at=captured_at)
        self.session.flush()
        return product

    def personalization(
        self, product: MarketProduct, schema: PersonalizationSchema, *, captured_at: datetime
    ) -> PersonalizationConfig:
        self.session.execute(
            select(MarketProduct.id).where(MarketProduct.id == product.id).with_for_update()
        )
        schema = clean_schema(schema)
        payload = schema.model_dump(mode="json")
        self.validate_references(product, payload)
        latest = self.session.scalars(
            select(PersonalizationConfig)
            .where(PersonalizationConfig.product_id == product.id)
            .order_by(PersonalizationConfig.version.desc())
            .limit(1)
        ).one_or_none()
        if latest is not None and schema.coverage in {Coverage.FAILED, Coverage.NOT_ATTEMPTED}:
            diagnostic(
                product,
                "personalization",
                "previous_schema_preserved",
                "No new reliable personalization observation; kept previous schema",
            )
            return latest
        if latest is not None and schema.coverage == Coverage.PARTIAL:
            payload["evidence_ids"] = list(
                dict.fromkeys(
                    [
                        *latest.schema.get("evidence_ids", []),
                        *schema.model_dump(mode="json")["evidence_ids"],
                    ]
                )
            )
            for key in ("has_personalization", "has_live_preview"):
                if payload[key] is None and latest.schema.get(key) is not None:
                    payload[key] = latest.schema[key]
                    diagnostic(
                        product,
                        f"personalization.{key}",
                        "null_preserved",
                        "Kept the previous observed value",
                    )
            prior_fields = {item["key"]: item for item in latest.schema.get("fields", [])}
            new_fields = {item["key"]: item for item in schema.model_dump(mode="json")["fields"]}
            for key, previous in prior_fields.items():
                if key not in new_fields:
                    new_fields[key] = previous
                else:
                    new_fields[key]["evidence_ids"] = list(
                        dict.fromkeys(
                            [
                                *previous.get("evidence_ids", []),
                                *new_fields[key].get("evidence_ids", []),
                            ]
                        )
                    )
                    for field, value in previous.items():
                        if new_fields[key].get(field) is None and value is not None:
                            new_fields[key][field] = value
                            diagnostic(
                                product,
                                f"personalization.fields[{key}].{field}",
                                "null_preserved",
                                "Kept the previous observed value",
                            )
            payload["fields"] = list(new_fields.values())

        schema_cleaned = clean_schema(PersonalizationSchema.model_validate(payload))
        payload = schema_cleaned.model_dump(mode="json")
        product.has_photo_upload = schema_cleaned.has_photo_upload
        product.is_prompt_eligible = schema_cleaned.is_prompt_eligible
        product.personalization_kind = schema_cleaned.personalization_kind
        if isinstance(schema, PersonalizationResult) and schema.product_tags:
            merged_tags = list(dict.fromkeys([*(product.product_tags or []), *schema.product_tags]))
            product.product_tags = merged_tags
            product.tags = merged_tags
        self.replace_personalization_tree(product, schema_cleaned)

        # Evidence UUIDs change per observation; version the observed content, not its provenance.
        def without_evidence(value: Any) -> Any:
            if isinstance(value, dict):
                return {
                    key: without_evidence(item)
                    for key, item in value.items()
                    if key not in {"evidence_id", "evidence_ids"}
                }
            if isinstance(value, list):
                return [without_evidence(item) for item in value]
            return value

        digest = content_hash(without_evidence(payload))
        if latest is not None and latest.content_hash == digest:
            return latest
        config = PersonalizationConfig(
            product_id=product.id,
            version=latest.version + 1 if latest else 1,
            schema=payload,
            coverage=schema_cleaned.coverage,
            captured_at=captured_at,
            content_hash=digest,
            evidence_ids=payload["evidence_ids"],
        )
        merge_non_null(
            product, {"has_personalization": schema_cleaned.has_personalization}, product
        )
        self.session.add(config)
        self.session.flush()
        return config

    def replace_personalization_tree(
        self, product: MarketProduct, schema: PersonalizationSchema
    ) -> None:
        """Replace both normalized tables under the caller's product row lock."""
        self.session.execute(delete(FieldRow).where(FieldRow.product_id == product.id))
        rows: dict[str, FieldRow] = {}
        options: dict[tuple[str, str], OptionRow] = {}
        allowed = {
            "repeater_count",
            "choice",
            "image_swatch",
            "text",
            "textarea",
            "checkbox",
            "file",
            "select",
            "radio",
            "unknown",
        }
        for order, field in enumerate(schema.fields):
            field_type = {
                "image_choice": "image_swatch",
                "color_swatch": "image_swatch",
                "image_radio": "radio",
            }.get(field.type, field.type)
            row = FieldRow(
                product_id=product.id,
                field_key=field.key,
                label=field.label_raw or field.key,
                field_type=field_type if field_type in allowed else "unknown",
                is_repeatable=field.is_repeatable,
                repeat_min=field.repeat_min,
                repeat_max=field.repeat_max,
                required=field.required,
                max_length=field.max_length,
                default_value=str(field.default_value) if field.default_value is not None else None,
                placeholder=field.placeholder,
                display_order=order,
            )
            rows[field.key] = row
            self.session.add(row)
        self.session.flush()
        for field in schema.fields:
            for order, raw in enumerate(field.options or []):
                option = (
                    raw
                    if isinstance(raw, PersonalizationOption)
                    else PersonalizationOption(value_raw=raw, label_raw=str(raw))
                )
                key = option.option_key or str(option.value_raw)
                if (field.key, key) in options:
                    continue
                row_option = OptionRow(
                    field_id=rows[field.key].id,
                    option_key=key,
                    label=option.label_raw or str(option.value_raw),
                    image_url=option.image_url,
                    color_hex=option.color_hex,
                    is_default=option.is_default,
                    display_order=order,
                )
                self.session.add(row_option)
                options[(field.key, key)] = row_option
        self.session.flush()
        for field in schema.fields:
            row = rows[field.key]
            parent = options.get((field.parent_field_key or "", field.parent_option_key or ""))
            if parent and parent.field_id != row.id:
                row.parent_option_id = parent.id
            repeat = rows.get(field.repeat_by_key or "")
            if repeat and repeat.id != row.id:
                row.repeat_by_field_id = repeat.id
        self.session.flush()

    def raw_document(
        self,
        run: CrawlRun,
        source: Source,
        result: FetchResult,
        store: ObjectStore,
        *,
        settings: Settings,
        policy: SourcePolicy,
        level: CrawlLevel,
    ) -> RawDocument | None:
        if result.fetched_at.tzinfo is None:
            raise ValueError("raw document capture time requires a timezone")
        retention = RetentionPolicy.model_validate(
            source.retention_policy or DEFAULT_RETENTION_POLICY
        )
        if run.mode != "fixture":
            if not policy.permission_scope.raw_storage:
                return None
            AccessGate(settings).check(policy, level, "raw")
            if retention.raw_days is None:
                raise PolicyBlocked("raw storage requires a retention policy")
        if retention.raw_days == 0:
            return None
        key = content_key(result.content)
        url = canonical_url(result.final_url)
        existing = self.session.scalars(
            select(RawDocument).where(
                RawDocument.crawl_run_id == run.id,
                RawDocument.url == url,
                RawDocument.sha256 == key.rsplit("/", 1)[1],
            )
        ).first()
        if existing:
            return existing
        store.put(key, result.content)
        row = RawDocument(
            source_id=run.source_id,
            crawl_run_id=run.id,
            url=url,
            document_type="page",
            sha256=key.rsplit("/", 1)[1],
            storage_key=key,
            http_status=result.status,
            content_type=result.content_type,
            data_origin=run.data_origin,
            captured_at=result.fetched_at,
            retention_until=result.fetched_at + timedelta(days=retention.raw_days)
            if retention.raw_days is not None
            else None,
            retention_metadata=retention.model_dump(mode="json"),
        )
        self.session.add(row)
        self.session.flush()
        return row
