import hashlib
import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.logging import SENSITIVE
from app.crawlers.base.errors import PolicyBlocked


def canonical_url(url: str) -> str:
    """Remove tracking only; preserve variant, currency, locale and other context."""
    parts = urlsplit(url)
    if (
        parts.scheme.lower() not in {"http", "https"}
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.port not in {None, 80, 443}
    ):
        raise PolicyBlocked("invalid target URL")
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid", "msclkid"}
    ]
    if any(SENSITIVE.search(key) for key, _ in query):
        raise PolicyBlocked("credential-bearing query is not allowed")
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path or "/",
            urlencode(sorted(query)),
            "",
        )
    )


def content_hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def cursor_key(cursor: str) -> str:
    """Normalize URL cursors while retaining opaque adapter tokens exactly."""
    return canonical_url(cursor) if urlsplit(cursor).scheme in {"http", "https"} else cursor
