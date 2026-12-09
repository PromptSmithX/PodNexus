from urllib.parse import parse_qs, urlsplit

from app.crawlers.parsing.document import Document
from app.schemas.extraction import MarketContext


def observed_market_context(
    document: Document, url: str, *, currency: str | None = None
) -> MarketContext:
    """Extract observed market context from meaningful query params and html[lang]."""
    query = parse_qs(urlsplit(url).query)
    lang_node = document.tree.css_first("html[lang]")
    locale = query.get("locale", [None])[0] or (
        lang_node.attributes.get("lang") if lang_node else None
    )
    return MarketContext(
        locale=locale,
        country=query.get("country", [None])[0],
        currency=currency,
        variant=query.get("variant", [None])[0],
    )
