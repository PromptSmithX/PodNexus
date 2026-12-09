import argparse
import asyncio
import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.crawlers.pipeline.registry import register_default_adapters
from app.db import session_factory
from app.jobs.errors import RunControlError
from app.jobs.service import cancel_run, create_run, retry_job
from app.jobs.worker import Worker
from app.models import CrawlRun, Source
from app.schemas.api import DEFAULT_RETENTION_POLICY, CrawlLimits, CrawlRunCreate
from app.schemas.enums import AccessStatus, CrawlLevel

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
    except (RunControlError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
