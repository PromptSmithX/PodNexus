import json
import re
from urllib.parse import parse_qs, urlsplit, urlunsplit

from app.crawlers.parsing.context import observed_market_context
from app.crawlers.parsing.document import Document
from app.crawlers.parsing.prices import currency_code, parse_decimal
from app.crawlers.parsing.urls import normalize_url, product_handle
from app.schemas.extraction import DiscoveredProduct, DiscoveryPage


def _page_currency(document: Document) -> tuple[str, str] | None:
    og_curr = document.value("og_currency")
    code = currency_code(og_curr)
    if code:
        return code, document.registry.rules["og_currency"].selector
    for script in document.tree.css("script"):
        txt = script.text()
        if not txt:
            continue
        match = re.search(r"Shopify\.currency\s*=\s*(\{[^}]+\})", txt)
        if match:
            try:
                data = json.loads(match.group(1))
                code = currency_code(data.get("active"))
                if code:
                    return code, "script(Shopify.currency.active)"
            except ValueError:
                pass
        tib_match = re.search(r'shopCurrency\s*:\s*["\']([A-Za-z]{3})["\']', txt)
        if tib_match:
            code = currency_code(tib_match.group(1))
            if code:
                return code, "script(window.teeinblueShop.shopCurrency)"
    return None


def discover(document: Document, collection_url: str) -> DiscoveryPage:
    current_url = normalize_url(document.result.final_url)
    page_raw = parse_qs(urlsplit(current_url).query).get("page", ["1"])[0]
    page = int(page_raw) if page_raw.isdigit() and int(page_raw) > 0 else 1
    page_currency_info = _page_currency(document)
    products: list[DiscoveredProduct] = []
    seen: set[str] = set()
    is_page = urlsplit(current_url).path.startswith("/pages/")
    cards = document.nodes("page_product_links") if is_page else document.nodes("product_cards")
    for position, card in enumerate(cards, 1):
        raw_url = card.attributes.get("href") if is_page else document.value("product_links", card)
        if not raw_url:
            document.note(
                "products", "missing_product_url", f"Card at position {position} has no product URL"
            )
            continue
        normalized = normalize_url(raw_url, current_url)
        parts = urlsplit(normalized)
        url = urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") or "/", "", ""))
        if not product_handle(url) or parts.netloc != urlsplit(current_url).netloc:
            continue
        if url in seen:
            continue
        seen.add(url)
        start = len(document.evidence)
        document.html_evidence("source_url", raw_url, "product_links")
        document.html_evidence("canonical_url", raw_url, "product_links")
        document.html_evidence("position", position, "product_cards")
        title = document.value("card_title", card)
        price_raw = document.value("card_price", card)
        currency_raw = document.value("card_currency", card)
        thumbnail_raw = document.value("card_image", card)
        thumbnail = normalize_url(thumbnail_raw, current_url) if thumbnail_raw else None
        badges = [
            node.text(separator=" ", strip=True) for node in document.nodes("card_badges", card)
        ]
        for field, raw, selector in (
            ("title", title, "card_title"),
            ("price", price_raw, "card_price"),
            ("currency", currency_raw, "card_currency"),
            ("thumbnail_url", thumbnail_raw, "card_image"),
            ("badges", badges, "card_badges"),
            ("collection_url", collection_url, "product_cards"),
            ("page", page, "product_cards"),
        ):
            if raw is not None and raw != []:
                document.html_evidence(field, raw, selector)
        currency = currency_code(currency_raw) or currency_code(price_raw)
        if currency is None and page_currency_info is not None:
            currency, curr_locator = page_currency_info
            document.add_evidence("currency", currency, curr_locator)
        market_context = observed_market_context(document, current_url, currency=currency)
        parsed_price = (
            parse_decimal(price_raw, market_context.locale) if currency is not None else None
        )
        products.append(
            DiscoveredProduct(
                source_url=url,
                canonical_url=url,
                title=title,
                thumbnail_url=thumbnail,
                price=parsed_price,
                currency=currency,
                collection_url=normalize_url(collection_url),
                position=position,
                page=page,
                cursor=current_url,
                sort_order=parse_qs(urlsplit(current_url).query).get("sort_by", [None])[0],
                badges=badges,
                captured_at=document.result.fetched_at,
                market_context=market_context,
                evidence=document.evidence[start:],
                data_origin=document.context.data_origin,
            )
        )
    next_raw = document.value("next_page")
    next_cursor = normalize_url(next_raw, current_url) if next_raw else None
    # Earlier-page loops are deliberately exposed for the pipeline's visited_cursors set.
    if next_cursor == current_url:
        document.note("next_cursor", "repeated_cursor", "Next cursor points to the current page")
        next_cursor = None
    collections: list[str] = []
    for node in document.nodes("collection_links"):
        raw = node.attributes.get("href")
        if raw:
            linked_parts = urlsplit(normalize_url(raw, current_url))
            if not re.fullmatch(r"/collections/[^/]+/?", linked_parts.path):
                continue
            if is_page and "ornament" not in linked_parts.path.lower():
                continue
            url = urlunsplit(
                (linked_parts.scheme, linked_parts.netloc, linked_parts.path.rstrip("/"), "", "")
            )
            if urlsplit(url).netloc == urlsplit(current_url).netloc and url not in collections:
                collections.append(url)
    return DiscoveryPage(
        collection_url=normalize_url(collection_url),
        products=products,
        next_cursor=next_cursor,
        collection_urls=collections,
        diagnostics=document.diagnostics,
        parser_version=document.context.parser_version,
        selector_version=document.context.selector_version,
        data_origin=document.context.data_origin,
    )
