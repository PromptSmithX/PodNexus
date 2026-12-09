import argparse
import asyncio
import json
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.crawlers.pipeline.registry import register_default_adapters
from app.db import session_factory
from app.jobs.errors import RunControlError
from app.jobs.service import cancel_run, create_run, retry_job
from app.jobs.worker import Worker
from app.models import CrawlRun, Source, Supplier, WorkflowRun
from app.schemas.api import DEFAULT_RETENTION_POLICY, CrawlLimits, CrawlRunCreate
from app.schemas.enums import (
    AccessStatus,
    CrawlLevel,
    DataOrigin,
    ProviderProfile,
    SupplierApproval,
    WorkflowMode,
)
from app.schemas.workflow import DevelopmentRunCreate
from app.storage import LocalObjectStore
from app.workflows.engine import create_run as create_workflow_run
from app.workflows.engine import drain_workflow
from app.workflows.errors import WorkflowControlError

SEED_COLLECTION_URLS = [
    "https://pawfecthouse.com/collections",
    "https://pawfecthouse.com/collections/trending-products",
    "https://pawfecthouse.com/collections/friendship-gifts",
    "https://pawfecthouse.com/collections/gifts-for-bestie",
    "https://pawfecthouse.com/collections/national-pet-day-gifts",
]
SEED_HOSTS = {
    "allowed_hosts": ["pawfecthouse.com", "www.pawfecthouse.com", "api.teeinblue.com"],
    "image_cdn_hosts": ["cdn.shopify.com", "pawfecthouse.com"],
    "browser_asset_hosts": [
        "cdn.shopify.com",
        "sdk.teeinblue.com",
        "cdn.teeinblue.com",
        "snap-api.teeinblue.com",
    ],
}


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
    for key, hosts in SEED_HOSTS.items():
        current = list(config.get(key) or [])
        missing = [host for host in hosts if host not in current]
        if missing:
            config[key] = current + missing
            changed = True
    if changed:
        source.config = config
        session.flush()


def main(argv: list[str] | None = None) -> None:
    register_default_adapters()
    parser = argparse.ArgumentParser(description="POD Intelligence crawler")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed")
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
    args = parser.parse_args(argv)
    sessions = session_factory()
    try:
        with sessions() as session, session.begin():
            if args.command == "seed":
                seed(session)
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
                    DataOrigin.FIXTURE if wf_mode == WorkflowMode.FIXTURE else DataOrigin.AUTHORIZED_LIVE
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
