"""URL identity normalization, independent of the Fetcher's security validation."""

from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

TRACKING_PARAMS = frozenset(
    {"_pos", "_sid", "_ss", "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid"}
)


def normalize_url(url: str, base_url: str | None = None) -> str:
    parts = urlsplit(urljoin(base_url or "", url.strip()))
    host = parts.netloc.lower()
    query = sorted(
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMS
    )
    return urlunsplit((parts.scheme.lower(), host, parts.path, urlencode(query), ""))


def product_handle(url: str) -> str | None:
    parts = urlsplit(url).path.strip("/").split("/")
    if "products" in parts:
        index = parts.index("products") + 1
        if index < len(parts) and parts[index]:
            return parts[index]
    return None


def same_product(left: str, right: str) -> bool:
    a, b = urlsplit(normalize_url(left)), urlsplit(normalize_url(right))
    return a.netloc == b.netloc and a.path.rstrip("/") == b.path.rstrip("/")
