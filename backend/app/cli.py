import argparse

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import session_factory
from app.models import Source
from app.schemas.enums import AccessStatus

SEED_COLLECTION_URLS = [
    "https://pawfecthouse.com/collections",
    "https://pawfecthouse.com/collections/trending-products",
    "https://pawfecthouse.com/collections/friendship-gifts",
    "https://pawfecthouse.com/collections/gifts-for-bestie",
    "https://pawfecthouse.com/collections/national-pet-day-gifts",
]


def seed(session: Session) -> None:
    session.execute(
        insert(Source)
        .values(
            domain="pawfecthouse.com",
            access_status=AccessStatus.PENDING,
            config={
                "seed_collection_urls": SEED_COLLECTION_URLS,
                "allowed_hosts": ["pawfecthouse.com"],
                "image_cdn_hosts": [],
                "selector_version": None,
            },
            permission_scope={
                "levels": [],
                "images": False,
                "raw_storage": False,
                "screenshots": False,
            },
            rate_limit=None,
        )
        .on_conflict_do_nothing(index_elements=[Source.domain])
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="POD Intelligence foundation")
    parser.add_argument("command", choices=["seed"])
    parser.parse_args()
    with session_factory()() as session:
        seed(session)
        session.commit()


if __name__ == "__main__":
    main()
