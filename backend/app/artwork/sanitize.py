"""Only abstract, bounded market insights may cross the creative boundary."""

import re
from collections.abc import Iterable, Mapping
from html import unescape
from typing import Any
from urllib.parse import urlsplit

FIELDS = frozenset(
    {
        "niche",
        "recipient",
        "occasion",
        "emotion",
        "product_type",
        "technique",
        "personalization_mechanism",
        "gaps",
    }
)
UNSAFE = re.compile(
    r"https?://|www\.|\b[a-z0-9-]+\.(?:[a-z]{2,})(?:[/\s]|$)|<[^>]*>|ignore\s+(?:all\s+)?(?:previous|prior)|system\s*:|assistant\s*:|developer\s*:|(?:image|img|reference|asset)[_-]?(?:url|ref|id)|data:image|(?:follow|override)\s+(?:these|the|all)\s+instructions",
    re.I,
)


def source_denylist(sources: Iterable[Mapping[str, Any]]) -> set[str]:
    result = {"pawfecthouse", "teeinblue"}
    for source in sources:
        for key in ("brand", "name", "competitor", "domain", "source_url", "canonical_url"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                result.add(value.strip().casefold())
                try:
                    host = (
                        urlsplit(value if "://" in value else "https://" + value).hostname
                        if key in {"domain", "source_url", "canonical_url"}
                        else None
                    )
                except ValueError:
                    host = None
                if host:
                    result.add(host.casefold())
                    result.update(p for p in host.split(".")[:-1] if len(p) > 2 and p != "www")
    return result


def clean_text(value: str, denylist: Iterable[str] = ()) -> str:
    value = unescape(value).strip()
    if UNSAFE.search(value) or any(v.casefold() in value.casefold() for v in denylist if v):
        return ""
    return " ".join(value.split())[:600]


def scrub_text(value: str, denylist: Iterable[str] = ()) -> tuple[str, bool]:
    """Remove offending words/phrases from text instead of rejecting the whole string."""
    original = unescape(value).strip()
    scrubbed = UNSAFE.sub(" ", original)
    for term in denylist:
        if term:
            scrubbed = re.sub(re.escape(term), " ", scrubbed, flags=re.IGNORECASE)
    cleaned = " ".join(scrubbed.split())[:600]
    changed = cleaned != " ".join(original.split())[:600]
    return cleaned, changed


def creative_context(
    context: Mapping[str, Any], *, sources: Iterable[Mapping[str, Any]] = ()
) -> dict[str, Any]:
    """Drop suspicious fields entirely; never try to preserve hostile prose."""
    denylist = source_denylist(sources)
    result: dict[str, Any] = {}
    for key in sorted(FIELDS & context.keys()):
        value = context[key]
        if isinstance(value, str):
            if cleaned := clean_text(value, denylist):
                result[key] = cleaned
        elif isinstance(value, list):
            result[key] = [
                cleaned
                for item in value[:12]
                if isinstance(item, str) and (cleaned := clean_text(item, denylist))
            ]
    return result
