"""Durable Printify sync ticks. Network work occurs outside all DB transactions."""

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
from pydantic import SecretStr
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import (
    MarketProduct,
    Supplier,
    SupplierImport,
    SupplierSyncRun,
    WorkflowRun,
    utcnow,
)
from app.schemas.enums import DataOrigin, ImportStatus, SupplierApproval, WorkflowMode
from app.storage import ObjectStore, content_key
from app.suppliers.connectors.base import ConnectorError, PrintifyBlueprint
from app.suppliers.connectors.mapping import classify_title, map_variant
from app.suppliers.connectors.printify import PrintifyConnector
from app.suppliers.connectors.printify_fixture import fixture_printify_transport
from app.suppliers.link_resolver import FALLBACK, resolve_link

COUNTERS = (
    "blueprints_indexed",
    "blueprints_enriched",
    "providers",
    "variants",
    "revisions_created",
    "revisions_unchanged",
    "errors",
    "requests",
    "skipped",
)
MAX_BLUEPRINTS = 50
# Blueprints per family the market actually sells (e.g. every Printify swim-trunks blueprint).
MAX_PER_SOURCE_FAMILY = 8


class LeaseLost(Exception):
    pass


def ensure_printify_supplier(session: Session) -> Supplier:
    from app.suppliers.registry import CatalogError

    session.execute(
        insert(Supplier)
        .values(
            id=uuid4(),
            code="printify",
            name="Printify",
            connector="printify",
            connector_config={},
            approval_status=SupplierApproval.APPROVED,
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            source_ref="https://developers.printify.com/",
        )
        .on_conflict_do_nothing(index_elements=[Supplier.code])
    )
    row = session.scalar(select(Supplier).where(Supplier.code == "printify"))
    assert row is not None
    if row.connector != "printify":
        raise CatalogError("supplier_connector_conflict", 409)
    return row


def ensure_printify_fixture_supplier(session: Session) -> Supplier:
    from app.suppliers.registry import CatalogError

    session.execute(
        insert(Supplier)
        .values(
            id=uuid4(),
            code="printify-fixture",
            name="SYNTHETIC Printify fixture",
            connector="printify",
            connector_config={},
            approval_status=SupplierApproval.APPROVED,
            data_origin=DataOrigin.FIXTURE,
            source_ref="https://developers.printify.com/",
        )
        .on_conflict_do_nothing(index_elements=[Supplier.code])
    )
    row = session.scalar(select(Supplier).where(Supplier.code == "printify-fixture"))
    assert row is not None
    if row.connector != "printify" or row.data_origin != DataOrigin.FIXTURE:
        raise CatalogError("supplier_connector_conflict", 409)
    return row


def request_sync(
    session: Session,
    supplier_id: UUID,
    *,
    trigger: str,
    workflow_run_id: UUID | None = None,
    blueprint_ids: list[int] | None = None,
) -> SupplierSyncRun:
    """Queue a catalog sync; with blueprint_ids, only those blueprints are fetched.

    A targeted sync skips the catalog index and enriches just the named blueprints, so
    adding one missing blank costs a handful of requests instead of a full re-sync.
    """
    from app.suppliers.registry import CatalogError, supplier

    owner = supplier(session, supplier_id, lock=True)
    if owner.connector != "printify":
        raise CatalogError("unsupported_supplier_connector", 409)
    if trigger not in {"manual", "schedule", "run"}:
        raise CatalogError("invalid_sync_trigger")
    active = session.scalar(
        select(SupplierSyncRun).where(
            SupplierSyncRun.supplier_id == supplier_id,
            SupplierSyncRun.status.in_(["queued", "running"]),
        )
    )
    if active:
        return active
    run = SupplierSyncRun(
        supplier_id=supplier_id,
        connector="printify",
        trigger=trigger,
        workflow_run_id=workflow_run_id,
        status="queued",
        attempt=0,
        checkpoint=(
            {
                "phase": "enrich",
                "cursor": 0,
                "blueprints": [{"id": int(b)} for b in dict.fromkeys(blueprint_ids)],
                "done_blueprints": [],
                "targeted": True,
            }
            if blueprint_ids
            else {"phase": "index", "cursor": 0, "done_blueprints": []}
        ),
        counters=dict.fromkeys(COUNTERS, 0),
    )
    session.add(run)
    session.flush()
    return run


def sync_freshness(
    session: Session, supplier_id: UUID, settings: Settings, *, now: datetime | None = None
) -> dict[str, Any]:
    last = session.scalar(
        select(SupplierSyncRun)
        .where(
            SupplierSyncRun.supplier_id == supplier_id,
            SupplierSyncRun.status == "succeeded",
        )
        .order_by(SupplierSyncRun.finished_at.desc())
        .limit(1)
    )
    return {
        "last_sync_at": last.finished_at if last else None,
        "stale": not last
        or not last.finished_at
        or last.finished_at
        <= (now or utcnow()) - timedelta(hours=settings.printify_sync_interval_hours),
    }


def schedule_refresh(session: Session, settings: Settings, *, now: datetime | None = None) -> None:
    if not settings.printify_api_token or not settings.printify_api_token.get_secret_value():
        return
    owner = ensure_printify_supplier(session)
    if owner.data_origin != DataOrigin.AUTHORIZED_LIVE:
        return
    locked_owner = session.scalar(select(Supplier).where(Supplier.id == owner.id).with_for_update())
    if locked_owner is None:
        return
    owner = locked_owner
    now = now or utcnow()
    if not sync_freshness(session, owner.id, settings, now=now)["stale"]:
        return
    slot = int(now.timestamp()) // (settings.printify_sync_interval_hours * 3600)
    if owner.connector_config.get("schedule_slot") == slot:
        return
    request_sync(session, owner.id, trigger="schedule")
    owner.connector_config = dict(owner.connector_config) | {"schedule_slot": slot}


def error_payload(exc: ConnectorError, run_id: UUID) -> dict[str, Any]:
    return {
        "code": exc.code,
        "message": "Không thể hoàn tất đồng bộ Printify.",
        "action": exc.action,
        "run_id": str(run_id),
        "task_id": None,
        "retryable": exc.retryable,
    }


async def process_next_sync(
    sessions: Callable[[], Session],
    settings: Settings,
    store: ObjectStore,
    owner: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    with sessions() as session, session.begin():
        if transport is None:
            schedule_refresh(session, settings)
        run = session.scalar(
            select(SupplierSyncRun)
            .where(
                SupplierSyncRun.status.in_(["queued", "running"]),
                SupplierSyncRun.available_at <= utcnow(),
                or_(SupplierSyncRun.lease_until.is_(None), SupplierSyncRun.lease_until <= utcnow()),
            )
            .order_by(SupplierSyncRun.created_at, SupplierSyncRun.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if not isinstance(run, SupplierSyncRun):
            return False
        catalog_owner = session.scalar(
            select(Supplier).where(Supplier.id == run.supplier_id).with_for_update()
        )
        if catalog_owner is None:
            run.status, run.finished_at = "failed", utcnow()
            run.error = error_payload(ConnectorError("supplier_not_found", retryable=False), run.id)
            return True
        connector_settings = settings
        if transport is None and run.workflow_run_id is not None:
            wf = session.get(WorkflowRun, run.workflow_run_id)
            if (
                wf is not None
                and wf.mode == WorkflowMode.FIXTURE
                and isinstance(wf.params, dict)
                and wf.params.get("profile") == "offline"
            ):
                transport = fixture_printify_transport()
                connector_settings = settings.model_copy(
                    update={
                        "printify_api_token": SecretStr("SYNTHETIC-offline-fixture"),
                        "printify_min_delay_seconds": 0.0,
                        "printify_max_delay_seconds": 0.0,
                    }
                )
        fixture = transport is not None
        if fixture and catalog_owner.data_origin == DataOrigin.AUTHORIZED_LIVE:
            # Never relabel a populated live catalog as fixture.
            from app.models import SupplierBlank

            if session.scalar(
                select(SupplierBlank.id)
                .where(SupplierBlank.supplier_id == catalog_owner.id)
                .limit(1)
            ):
                from app.suppliers.registry import CatalogError

                raise CatalogError("mixed_data_origin")
            catalog_owner.data_origin = DataOrigin.FIXTURE
            catalog_owner.name = "SYNTHETIC Printify fixture"
        if not fixture and catalog_owner.data_origin != DataOrigin.AUTHORIZED_LIVE:
            run.status, run.finished_at = "blocked", utcnow()
            run.error = error_payload(ConnectorError("printify_fixture_requires_transport"), run.id)
            return True
        fence = f"{owner}:{uuid4()}"
        run.lease_owner, run.lease_until = fence, utcnow() + timedelta(seconds=120)
        run.status, run.started_at, run.attempt = (
            "running",
            run.started_at or utcnow(),
            run.attempt + 1,
        )
        run_id, supplier_id = run.id, run.supplier_id
        checkpoint, counters = dict(run.checkpoint), dict(run.counters)
        session.flush()

    def locked(session: Session) -> SupplierSyncRun:
        current = session.scalar(
            select(SupplierSyncRun).where(SupplierSyncRun.id == run_id).with_for_update()
        )
        if (
            not current
            or current.lease_owner != fence
            or not current.lease_until
            or current.lease_until <= utcnow()
        ):
            raise LeaseLost()
        return current

    def before_request(count: int) -> None:
        with sessions() as session, session.begin():
            current = locked(session)
            current.lease_until = utcnow() + timedelta(seconds=120)
            current.counters = dict(current.counters) | {"requests": count}

    def before_wait(delay: float) -> None:
        with sessions() as session, session.begin():
            current = locked(session)
            current.lease_until = utcnow() + timedelta(seconds=max(120, delay + 60))

    def finish(status: str | None = None, exc: ConnectorError | None = None) -> None:
        with sessions() as session, session.begin():
            current = locked(session)
            current.checkpoint, current.counters = checkpoint, counters
            current.lease_owner = current.lease_until = None
            if status:
                current.status, current.finished_at = status, utcnow()
            if exc:
                current.error = error_payload(exc, run_id)

    try:
        async with PrintifyConnector(
            connector_settings,
            transport=transport,
            requests_used=counters.get("requests", 0),
            before_request=before_request,
            before_wait=before_wait,
        ) as connector:
            try:
                if checkpoint.get("phase", "index") == "index":
                    blueprints = await connector.list_blueprints()
                    counters["blueprints_indexed"] = len(blueprints)
                    # Families needed by the collected market products go first, so the
                    # same-type blank always exists; other supported families fill the cap.
                    with sessions() as session:
                        titles = list(
                            session.scalars(
                                select(MarketProduct.title).where(
                                    MarketProduct.data_origin
                                    == (
                                        DataOrigin.FIXTURE
                                        if fixture
                                        else DataOrigin.AUTHORIZED_LIVE
                                    )
                                )
                            )
                        )
                    wanted = {f for f in (classify_title(t) for t in titles) if f}
                    typed = [(classify_title(b.title), b) for b in blueprints]
                    priority = [b for f, b in typed if f in wanted]
                    rest = [b for f, b in typed if f and f not in wanted]
                    per_family: dict[str, int] = {}
                    picked = []
                    for b in priority:
                        family = classify_title(b.title) or ""
                        if per_family.get(family, 0) < MAX_PER_SOURCE_FAMILY:
                            per_family[family] = per_family.get(family, 0) + 1
                            picked.append(b)
                    picked += rest[: max(0, MAX_BLUEPRINTS - len(picked))]
                    selected = [b.model_dump(mode="json") for b in picked]
                    raw = json.dumps(
                        [b.model_dump(mode="json") for b in blueprints], sort_keys=True
                    ).encode()
                    key = content_key(raw)
                    store.put(key, raw)
                    checkpoint.update(
                        phase="enrich",
                        cursor=0,
                        blueprints=selected,
                        index_key=key,
                        done_blueprints=[],
                    )
                else:
                    selected = checkpoint.get("blueprints", [])
                    cursor = int(checkpoint.get("cursor", 0))
                    if cursor < len(selected):
                        bp_id = int(selected[cursor]["id"])
                        records: list[tuple[dict[str, Any], dict[str, Any]]] = []
                        item_errors: list[str] = []
                        try:
                            blueprint = await connector.blueprint(bp_id)
                            guide = await connector.size_guide(bp_id)
                            providers = await connector.providers(bp_id)
                            counters["providers"] += len(providers)
                            for provider in providers:
                                try:
                                    variants = await connector.variants(bp_id, provider.id)
                                    counters["variants"] += len(variants)
                                    for variant in variants:
                                        try:
                                            records.append(
                                                map_variant(
                                                    supplier_id,
                                                    blueprint,
                                                    provider,
                                                    variant,
                                                    guide,
                                                    settings.printify_target_market,
                                                )
                                            )
                                        except ValueError:
                                            counters["skipped"] += 1
                                except ConnectorError as exc:
                                    if exc.code in {
                                        "BLOCKED_NO_CREDENTIALS",
                                        "printify_request_budget",
                                    }:
                                        raise
                                    item_errors.append(exc.code)
                            counters["blueprints_enriched"] += 1
                            counters["errors"] += len(item_errors)
                            counters["requests"] = connector.requests
                            checkpoint["done_blueprints"] = [
                                *checkpoint.get("done_blueprints", []),
                                bp_id,
                            ]
                            checkpoint["cursor"] = cursor + 1
                            if item_errors:
                                checkpoint["item_errors"] = [
                                    *checkpoint.get("item_errors", []),
                                    {"blueprint_id": bp_id, "codes": item_errors},
                                ]
                            await persist_blueprint(
                                sessions,
                                locked,
                                supplier_id,
                                blueprint,
                                records,
                                counters,
                                checkpoint=checkpoint,
                                fixture=fixture,
                                transport=transport,
                                item_errors=item_errors,
                            )
                        except ConnectorError as exc:
                            if exc.code in {"BLOCKED_NO_CREDENTIALS", "printify_request_budget"}:
                                raise
                            if exc.code == "printify_not_found":
                                counters["skipped"] += 1
                            item_errors.append(exc.code)
                        if checkpoint.get("cursor") == cursor:
                            counters["errors"] += len(item_errors)
                            checkpoint["done_blueprints"] = [
                                *checkpoint.get("done_blueprints", []),
                                bp_id,
                            ]
                            checkpoint["cursor"] = cursor + 1
                            checkpoint["item_errors"] = [
                                *checkpoint.get("item_errors", []),
                                {"blueprint_id": bp_id, "codes": item_errors},
                            ]
                counters["requests"] = connector.requests
                done = checkpoint.get("cursor", 0) >= len(checkpoint.get("blueprints", []))
                if done:
                    checkpoint["phase"] = "done"
                finish(("partial" if counters["errors"] else "succeeded") if done else None)
            except ConnectorError:
                counters["requests"] = connector.requests
                raise
    except ConnectorError as exc:
        counters["errors"] += 1
        finish(
            "blocked"
            if exc.code == "BLOCKED_NO_CREDENTIALS"
            else "partial"
            if counters["blueprints_enriched"]
            else "failed",
            exc,
        )
    except LeaseLost:
        pass
    return True


async def persist_blueprint(
    sessions: Callable[[], Session],
    locked: Callable[[Session], SupplierSyncRun],
    supplier_id: UUID,
    blueprint: PrintifyBlueprint,
    records: list[tuple[dict[str, Any], dict[str, Any]]],
    counters: dict[str, Any],
    *,
    checkpoint: dict[str, Any],
    fixture: bool,
    transport: httpx.AsyncBaseTransport | None,
    item_errors: list[str],
) -> None:
    from app.suppliers.importer import digest, normalize, upsert_catalog_row
    from app.suppliers.registry import supplier

    with sessions() as session:
        catalog_owner = supplier(session, supplier_id)
        links = dict(catalog_owner.connector_config.get("links", {}))
    # Mock transport syncs do not resolve public links; resolver has separate transport tests.
    link = links.get(str(blueprint.id)) or {
        "product_url": FALLBACK,
        "url_kind": "catalog_fallback",
        "url_verified_at": None,
        "url_evidence": {"warning": "supplier_product_link_unverified"},
    }
    if not fixture:
        link = await resolve_link(
            blueprint, previous=links.get(str(blueprint.id)), transport=transport
        )
    with sessions() as session, session.begin():
        current = locked(session)
        catalog_owner = supplier(session, supplier_id, lock=True)
        links[str(blueprint.id)] = link
        catalog_owner.connector_config = dict(catalog_owner.connector_config) | {"links": links}
        raw = {"records": records, "errors": item_errors}
        file_hash = digest(raw)
        imported = session.scalar(
            select(SupplierImport).where(
                SupplierImport.supplier_id == supplier_id, SupplierImport.file_hash == file_hash
            )
        )
        if imported is None:
            imported = SupplierImport(
                supplier_id=supplier_id,
                format="json",
                status=ImportStatus.COMMITTED,
                file_hash=file_hash,
                row_count=len(records),
                normalized_rows=[r for r, _ in records],
                report={
                    "data_label": "SYNTHETIC" if fixture else "live",
                    "raw_evidence": [e for _, e in records],
                    "errors": item_errors,
                    "template_sources": {},
                },
                actor="printify-sync",
                data_origin=catalog_owner.data_origin,
                committed_at=utcnow(),
            )
            session.add(imported)
            session.flush()
        for row, evidence in records:
            revision, created = upsert_catalog_row(
                session, supplier_id, normalize(row, supplier_id), imported.id, evidence=evidence
            )
            revision.product_url, revision.url_kind, revision.url_evidence = (
                link["product_url"],
                link["url_kind"],
                link["url_evidence"],
            )
            revision.url_verified_at = (
                datetime.fromisoformat(link["url_verified_at"])
                if link.get("url_verified_at")
                else None
            )
            counters["revisions_created" if created else "revisions_unchanged"] += 1
        current.checkpoint = dict(checkpoint)
        current.counters = dict(counters)
