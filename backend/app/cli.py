import argparse
import asyncio
import json
import sys
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.settings import Settings, get_settings
from app.crawlers.pipeline.registry import register_default_adapters
from app.db import session_factory
from app.jobs.errors import RunControlError
from app.jobs.service import cancel_run, create_run, retry_job
from app.jobs.worker import Worker
from app.models import (
    CrawlRun,
    IdeaRevision,
    MarketProduct,
    ProductIdea,
    Source,
    Supplier,
    WorkflowEvent,
    WorkflowRun,
    WorkflowStageJob,
)
from app.schemas.api import DEFAULT_RETENTION_POLICY, CrawlLimits, CrawlRunCreate
from app.schemas.enums import (
    AccessStatus,
    CrawlLevel,
    DataOrigin,
    ProviderProfile,
    StageName,
    SupplierApproval,
    WorkflowMode,
)
from app.schemas.workflow import DevelopmentRunCreate
from app.storage import LocalObjectStore, ObjectStore
from app.suppliers.demo import seed_demo_catalog
from app.workflows.engine import create_run as create_workflow_run
from app.workflows.engine import drain_workflow
from app.workflows.errors import WorkflowControlError

SEED_COLLECTION_URLS = ["https://pawfecthouse.com/pages/ornament"]
# The demo continues to use the recorded fixture entry point.
FIXTURE_COLLECTION_URLS = ["https://pawfecthouse.com/collections"]

SEED_HOSTS = {
    "allowed_hosts": ["pawfecthouse.com", "www.pawfecthouse.com", "api.teeinblue.com"],
    "image_cdn_hosts": ["cdn.shopify.com", "pawfecthouse.com", "cdn.teeinblue.com"],
    "browser_asset_hosts": [
        "cdn.shopify.com",
        "sdk.teeinblue.com",
        "cdn.teeinblue.com",
        "snap-api.teeinblue.com",
    ],
}


def reset_catalog(session: Session) -> None:
    """Reset crawler data and dependent research outputs, preserving source configuration."""
    from sqlalchemy import text

    session.execute(text("TRUNCATE TABLE market_products, collections, crawl_runs CASCADE"))


def seed(session: Session) -> None:
    session.execute(
        insert(Source)
        .values(
            domain="pawfecthouse.com",
            access_status=AccessStatus.APPROVED,
            config={
                "seed_collection_urls": SEED_COLLECTION_URLS,
                **SEED_HOSTS,
                "selector_version": None,
            },
            permission_scope={
                "levels": ["discovery", "detail", "personalization"],
                "images": True,
                "raw_storage": True,
                "screenshots": False,
            },
            rate_limit={"requests_per_second": 0.5, "max_requests_per_run": 1000},
            retention_policy=DEFAULT_RETENTION_POLICY,
        )
        .on_conflict_do_nothing(index_elements=[Source.domain])
    )
    # Existing rows (seeded by older versions) get any missing hosts merged in;
    # other config (seed URLs, schedule, ...) is left untouched.
    source = session.scalars(select(Source).where(Source.domain == "pawfecthouse.com")).one()
    config = dict(source.config or {})
    changed = False
    if "https://pawfecthouse.com/pages/ornament" not in config.get("seed_collection_urls", []):
        config["seed_collection_urls"] = SEED_COLLECTION_URLS
        changed = True
    for key, hosts in SEED_HOSTS.items():
        current = list(config.get(key) or [])
        missing = [host for host in hosts if host not in current]
        if missing:
            config[key] = current + missing
            changed = True
    if changed:
        source.config = config
        session.flush()


def seed_offline(
    sessions: Callable[[], Session],
    *,
    settings: Settings | None = None,
    store: ObjectStore | None = None,
) -> None:
    """Idempotently seed base sources and offline fixture market data for offline runs."""
    from app.setup.profiles import ensure_offline_isolated

    cfg = settings or get_settings()
    obj_store = store or LocalObjectStore(cfg.object_storage_path)
    with sessions() as session, session.begin():
        ensure_offline_isolated(session)
        seed(session)
        source = session.scalars(select(Source).where(Source.domain == "pawfecthouse.com")).one()
        source_id = source.id
        has_fixture_market = (
            session.scalar(
                select(MarketProduct.id)
                .where(MarketProduct.data_origin == DataOrigin.FIXTURE)
                .limit(1)
            )
            is not None
        )
    if not has_fixture_market:
        _run_fixture_crawl(
            sessions,
            source_id,
            "pawfecthouse",
            [CrawlLevel.DISCOVERY, CrawlLevel.DETAIL],
            settings=cfg,
            store=obj_store,
            seed_urls_override=FIXTURE_COLLECTION_URLS,
        )
        try:
            _run_fixture_crawl(
                sessions,
                source_id,
                "pawfecthouse_dynamic",
                [CrawlLevel.PERSONALIZATION],
                settings=cfg,
                store=obj_store,
            )
        except RunControlError:
            pass


def _run_fixture_crawl(
    sessions: Callable[[], Session],
    source_id: UUID,
    fixture_set: str,
    levels: list[CrawlLevel],
    *,
    settings: Settings,
    store: ObjectStore,
    seed_urls_override: list[str] | None = None,
) -> UUID:
    original_urls: list[str] | None = None
    if seed_urls_override is not None:
        with sessions() as session, session.begin():
            src = session.get(Source, source_id)
            assert src is not None
            cfg = dict(src.config or {})
            original_urls = list(cfg.get("seed_collection_urls") or [])
            cfg["seed_collection_urls"] = seed_urls_override
            src.config = cfg
    try:
        with sessions() as session, session.begin():
            run = create_run(
                session,
                CrawlRunCreate(
                    source_id=source_id,
                    fixture_set=fixture_set,
                    levels=levels,
                    limits=CrawlLimits(max_products=30),
                ),
                actor="cli",
            )
            run_id = run.id
        asyncio.run(Worker(sessions, settings=settings, store=store).drain(run_id=run_id))
        return run_id
    finally:
        if original_urls is not None:
            with sessions() as session, session.begin():
                src = session.get(Source, source_id)
                if src is not None:
                    cfg = dict(src.config or {})
                    cfg["seed_collection_urls"] = original_urls
                    src.config = cfg


def run_demo_phase2(
    sessions: Callable[[], Session],
    *,
    target_ideas: int = 5,
    settings: Settings | None = None,
    store: ObjectStore | None = None,
) -> dict[str, Any]:
    """Idempotently run the offline Phase 2 fixture vertical slice."""
    cfg = settings or get_settings()
    obj_store = store or LocalObjectStore(cfg.object_storage_path)
    with sessions() as session, session.begin():
        seed(session)
        source = session.scalars(select(Source).where(Source.domain == "pawfecthouse.com")).one()
        source_id = source.id

    _run_fixture_crawl(
        sessions,
        source_id,
        "pawfecthouse",
        [CrawlLevel.DISCOVERY, CrawlLevel.DETAIL],
        settings=cfg,
        store=obj_store,
        seed_urls_override=FIXTURE_COLLECTION_URLS,
    )
    _run_fixture_crawl(
        sessions,
        source_id,
        "pawfecthouse_dynamic",
        [CrawlLevel.PERSONALIZATION],
        settings=cfg,
        store=obj_store,
    )
    _run_fixture_crawl(
        sessions,
        source_id,
        "pawfecthouse_p2",
        [CrawlLevel.DISCOVERY, CrawlLevel.DETAIL],
        settings=cfg,
        store=obj_store,
        seed_urls_override=[
            "https://pawfecthouse.com/collections/p2-dup-a",
            "https://pawfecthouse.com/collections/p2-dup-b",
        ],
    )

    with sessions() as session, session.begin():
        supplier = session.scalars(
            select(Supplier).where(Supplier.code == "DEMO-SUPPLIER")
        ).one_or_none()
        if supplier is None:
            supplier = seed_demo_catalog(session, actor="cli", data_origin=DataOrigin.FIXTURE)
        elif supplier.data_origin != DataOrigin.FIXTURE:
            raise WorkflowControlError(
                409,
                "origin_mismatch",
                "DEMO-SUPPLIER must have fixture data_origin for demo-phase2",
            )
        supplier_id = supplier.id

        wf_run = create_workflow_run(
            session,
            DevelopmentRunCreate(
                mode=WorkflowMode.FIXTURE,
                provider_profile=ProviderProfile.MOCK,
                market_source_ids=[source_id],
                supplier_ids=[supplier_id],
                market="US",
                target_ideas=target_ideas,
                max_candidates=20,
                max_images=max(20, target_ideas * 4),
                max_cost_usd=Decimal("0.00"),
                snapshot_cutoff=None,
                reuse_existing_crawl=True,
            ),
            actor="cli",
            settings=cfg,
        )
        wf_run_id = wf_run.id

    asyncio.run(drain_workflow(sessions, cfg, obj_store, run_id=wf_run_id))

    with sessions() as session:
        finished_wf = session.get(WorkflowRun, wf_run_id)
        assert finished_wf is not None
        outputs: list[dict[str, Any]] = list(
            session.scalars(
                select(WorkflowStageJob.output_refs).where(
                    WorkflowStageJob.run_id == wf_run_id,
                    WorkflowStageJob.stage == StageName.PROPOSE,
                )
            )
        )
        revision_ids = {
            UUID(revision_id)
            for output in outputs
            for revision_id in (output or {}).get("idea_revision_ids", [])
        }
        idea_ids = [
            str(i.id)
            for i in session.scalars(
                select(ProductIdea)
                .join(IdeaRevision, IdeaRevision.idea_id == ProductIdea.id)
                .where(
                    ProductIdea.data_origin == DataOrigin.FIXTURE, IdeaRevision.id.in_(revision_ids)
                )
                .distinct()
                .order_by(ProductIdea.created_at, ProductIdea.id)
            )
        ]
        blocked_reasons = [
            reason
            for reason in session.scalars(
                select(WorkflowEvent.reason_code)
                .where(
                    WorkflowEvent.run_id == wf_run_id,
                    WorkflowEvent.event_type.in_(["stage_blocked", "stage_failed", "run_blocked"]),
                    WorkflowEvent.reason_code.is_not(None),
                )
                .order_by(WorkflowEvent.created_at)
            )
            if reason is not None
        ]
        return {
            "run_id": str(wf_run_id),
            "status": finished_wf.status.value,
            "data_origin": finished_wf.data_origin.value,
            "counters": finished_wf.counters,
            "idea_ids": idea_ids,
            "blocked_reasons": blocked_reasons,
        }


def reclassify_types(session: Session) -> dict[str, int]:
    """Re-derive Printify blank product types from blueprint titles (latest catalog index).

    Idempotent. Blanks whose title has no supported family become "unknown" and are never
    matched; nothing else changes.
    """
    from collections import Counter

    from sqlalchemy import select

    from app.intelligence.manifests import store_factory
    from app.models import BlankRevision, SupplierSyncRun
    from app.suppliers.connectors.mapping import classify_title

    key = next(
        (
            r.checkpoint.get("index_key")
            for r in session.scalars(
                select(SupplierSyncRun).order_by(SupplierSyncRun.created_at.desc())
            )
            if isinstance(r.checkpoint, dict) and r.checkpoint.get("index_key")
        ),
        None,
    )
    if key is None:
        raise SystemExit("no_catalog_index: run a Printify sync first")
    titles = {str(b["id"]): b.get("title") or "" for b in json.loads(store_factory().get(key))}
    counts: Counter[str] = Counter()
    for row in session.scalars(
        select(BlankRevision).where(BlankRevision.external_ids["connector"].astext == "printify")
    ):
        family = classify_title(titles.get(str(row.external_ids.get("blueprint_id")))) or "unknown"
        counts[family] += 1
        if row.product_type != family:
            row.product_type = family
            row.spec = {**(row.spec if isinstance(row.spec, dict) else {}), "product_type": family}
            counts["changed"] += 1
    session.commit()
    return dict(counts)


def reverify_geometry(session: Session) -> dict[str, int]:
    """Trust official Printify pixel geometry on existing rows.

    Idempotent. Sets blank geometry_status to verified and each template with positive
    placeholder px to verified, using the full print area as safe region when none is
    stored. Changes nothing else.
    """
    from app.models import BlankRevision, PrintTemplate
    from app.schemas.enums import SupplierApproval, TemplateStatus

    counts = {
        "checked": 0,
        "updated": 0,
        "already_verified": 0,
        "unchanged": 0,
        "templates_updated": 0,
        "approved": 0,
    }

    def px_ok(g: Any) -> bool:
        return (
            isinstance(g, dict)
            and isinstance(g.get("canvas_w"), int | float)
            and isinstance(g.get("canvas_h"), int | float)
            and g["canvas_w"] > 0
            and g["canvas_h"] > 0
        )

    for revision in session.scalars(select(BlankRevision)):
        if (revision.external_ids or {}).get("connector") != "printify":
            continue
        counts["checked"] += 1
        templates = list(
            session.scalars(
                select(PrintTemplate).where(PrintTemplate.blank_revision_id == revision.id)
            )
        )
        for template in templates:
            if not px_ok(template.geometry):
                continue
            geometry = dict(template.geometry or {})
            changed = template.status != TemplateStatus.VERIFIED
            if not geometry.get("safe"):
                geometry["safe"] = [{"rect": [0.0, 0.0, 1.0, 1.0]}]
                template.geometry = geometry
                changed = True
            if changed:
                template.status = TemplateStatus.VERIFIED
                counts["templates_updated"] += 1
        # Official Printify API blanks are approved unless an operator rejected them.
        if revision.approval_status == SupplierApproval.CANDIDATE:
            revision.approval_status = SupplierApproval.APPROVED
            counts["approved"] += 1
        if revision.geometry_status == "verified":
            counts["already_verified"] += 1
        elif templates and all(px_ok(t.geometry) for t in templates):
            revision.geometry_status = "verified"
            counts["updated"] += 1
        else:
            counts["unchanged"] += 1
    return counts


def main(argv: list[str] | None = None) -> None:
    from app.setup.cli import COMMANDS
    from app.setup.cli import main as operator_main

    arguments = sys.argv[1:] if argv is None else argv
    if arguments and arguments[0] in COMMANDS:
        raise SystemExit(operator_main(arguments))
    register_default_adapters()
    parser = argparse.ArgumentParser(description="POD Intelligence crawler")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed")
    reset = commands.add_parser("reset-catalog")
    reset.add_argument("--yes", action="store_true", required=True)
    commands.add_parser("seed-offline")
    commands.add_parser("reverify-geometry")
    commands.add_parser("reclassify-types")
    fixture = commands.add_parser("run-fixture")
    fixture.add_argument("--fixture-set", required=True)
    fixture.add_argument("--levels", default="discovery,detail")
    fixture.add_argument("--max-products", type=int, default=20)
    fixture.add_argument("--source-domain", default="pawfecthouse.com")
    retry = commands.add_parser("retry-job")
    retry.add_argument("id", type=UUID)
    cancel = commands.add_parser("cancel-run")
    cancel.add_argument("id", type=UUID)
    dev_run = commands.add_parser("dev-run")
    dev_run.add_argument("--mode", choices=["fixture", "live"], default="fixture")
    dev_run.add_argument("--provider-profile", choices=["mock", "configured"], default="mock")
    dev_run.add_argument("--market", default="US")
    dev_run.add_argument("--target-ideas", type=int, default=5)
    dev_run.add_argument("--max-candidates", type=int, default=10)
    dev_run.add_argument("--max-images", type=int, default=10)
    dev_run.add_argument("--max-cost-usd", default="0.00")
    sync_bp = commands.add_parser("sync-blueprint")
    sync_bp.add_argument("--supplier", type=UUID, required=True)
    sync_bp.add_argument("--blueprint", type=int, action="append", required=True)
    demo_p2 = commands.add_parser("demo-phase2")
    demo_p2.add_argument("--target-ideas", type=int, default=5)
    args = parser.parse_args(argv)
    sessions = session_factory()
    try:
        if args.command == "seed-offline":
            seed_offline(sessions)
            return
        if args.command == "demo-phase2":
            summary = run_demo_phase2(sessions, target_ideas=args.target_ideas)
            print(json.dumps(summary))
            if summary["status"] in {"failed", "blocked"}:
                raise SystemExit(1)
            return
        with sessions() as session, session.begin():
            if args.command == "reset-catalog":
                reset_catalog(session)
                return
            if args.command == "seed":
                seed(session)
                return
            if args.command == "reclassify-types":
                print(json.dumps(reclassify_types(session)))
                return
            if args.command == "reverify-geometry":
                print(json.dumps(reverify_geometry(session)))
                return
            if args.command == "sync-blueprint":
                from app.suppliers.sync import request_sync

                queued = request_sync(
                    session, args.supplier, trigger="manual", blueprint_ids=args.blueprint
                )
                print(
                    json.dumps(
                        {
                            "sync_run_id": str(queued.id),
                            "status": queued.status,
                            "blueprints": queued.checkpoint.get("blueprints"),
                        }
                    )
                )
                return
            if args.command == "retry-job":
                job = retry_job(session, args.id, actor="cli")
                print(json.dumps({"job_id": str(job.id), "state": job.state.value}))
                return
            if args.command == "cancel-run":
                canceled = cancel_run(session, args.id, actor="cli")
                print(json.dumps({"run_id": str(canceled.id), "status": canceled.status.value}))
                return
            if args.command == "dev-run":
                settings = get_settings()
                wf_mode = WorkflowMode(args.mode)
                origin = (
                    DataOrigin.FIXTURE
                    if wf_mode == WorkflowMode.FIXTURE
                    else DataOrigin.AUTHORIZED_LIVE
                )
                source_ids = list(
                    session.scalars(
                        select(Source.id).where(Source.access_status == AccessStatus.APPROVED)
                    )
                )
                supplier_ids = list(
                    session.scalars(
                        select(Supplier.id).where(
                            Supplier.approval_status == SupplierApproval.APPROVED,
                            Supplier.data_origin == origin
                            if wf_mode == WorkflowMode.FIXTURE
                            else Supplier.data_origin.in_(
                                [DataOrigin.AUTHORIZED_LIVE, DataOrigin.AUTHORIZED_IMPORT]
                            ),
                        )
                    )
                )
                wf_run = create_workflow_run(
                    session,
                    DevelopmentRunCreate(
                        mode=wf_mode,
                        provider_profile=ProviderProfile(args.provider_profile),
                        market_source_ids=source_ids,
                        supplier_ids=supplier_ids,
                        market=args.market,
                        target_ideas=args.target_ideas,
                        max_candidates=args.max_candidates,
                        max_images=args.max_images,
                        max_cost_usd=Decimal(args.max_cost_usd),
                        snapshot_cutoff=None,
                        reuse_existing_crawl=True,
                    ),
                    actor="cli",
                    settings=settings,
                )
                wf_run_id = wf_run.id
                session.commit()
                asyncio.run(
                    drain_workflow(
                        sessions,
                        settings,
                        LocalObjectStore(settings.object_storage_path),
                        run_id=wf_run_id,
                    )
                )
                with sessions() as read_session:
                    finished_wf = read_session.get(WorkflowRun, wf_run_id)
                    assert finished_wf is not None
                    print(
                        json.dumps(
                            {
                                "run_id": str(wf_run_id),
                                "status": finished_wf.status.value,
                                "data_origin": finished_wf.data_origin.value,
                                "counters": finished_wf.counters,
                            }
                        )
                    )
                    if finished_wf.status.value in {"failed", "blocked"}:
                        raise SystemExit(1)
                return
            source = session.scalars(
                select(Source).where(Source.domain == args.source_domain)
            ).one_or_none()
            if source is None:
                parser.error("source missing; run seed first or supply an existing --source-domain")
            run = create_run(
                session,
                CrawlRunCreate(
                    source_id=source.id,
                    fixture_set=args.fixture_set,
                    levels=[CrawlLevel(value.strip()) for value in args.levels.split(",")],
                    limits=CrawlLimits(max_products=args.max_products),
                ),
                actor="cli",
            )
            run_id = run.id
        asyncio.run(Worker(sessions).drain(run_id=run_id))
        with sessions() as session:
            finished = session.get(CrawlRun, run_id)
            assert finished is not None
            print(
                json.dumps(
                    {
                        "run_id": str(run_id),
                        "status": finished.status.value,
                        "data_origin": finished.data_origin.value,
                        "counters": finished.counters,
                    }
                )
            )
            if finished.status.value in {"failed", "blocked"}:
                raise SystemExit(1)
    except (RunControlError, WorkflowControlError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
