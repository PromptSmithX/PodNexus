"""Static, DB-free product extraction against the unverified selector registry."""

import json
import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any, TypeVar
from urllib.parse import urlsplit

from pydantic import JsonValue
from selectolax.parser import HTMLParser

from app.crawlers.parsing.context import observed_market_context
from app.crawlers.parsing.document import Document
from app.crawlers.parsing.jsonld import select_product, text_value
from app.crawlers.parsing.prices import currency_code, parse_count, parse_decimal
from app.crawlers.parsing.specs import parse_specs
from app.crawlers.parsing.urls import normalize_url, product_handle
from app.schemas.enums import (
    Coverage,
    DownloadStatus,
    EvidenceMethod,
    ExtractionStatus,
    ImageRole,
    RatingScope,
)
from app.schemas.extraction import (
    ExtractedProduct,
    ExtractedVariant,
    ImageMeta,
    MarketSignals,
    PersonalizationField,
    PersonalizationSchema,
    SalesSignal,
)

T = TypeVar("T")


def _detect_static_provider(document: Document) -> tuple[str, str] | None:
    tpd = document.value("teeinblue_product_data")
    if tpd and ("isTeeInBlueProduct: true" in tpd or '"isTeeInBlueProduct": true' in tpd):
        return "teeinblue", "script#teeinblue-product-data"
    for script in document.tree.css("script[src]"):
        src = script.attributes.get("src") or ""
        if "teeinblue.com" in src:
            return "teeinblue", f"script[src*='teeinblue.com'] ({src[:120]})"
        if "customily.com" in src:
            return "customily", f"script[src*='customily.com'] ({src[:120]})"
    if document.tree.css_first("[class*='customily'], [id*='customily']"):
        return "customily", "[class*='customily'], [id*='customily']"
    return None


def personalization(document: Document, *, attach_evidence: bool = True) -> PersonalizationSchema:
    upload = document.tree.css_first(
        '.tee-field input[type="file"], [data-personalization] input[type="file"], [data-personalization-form] input[type="file"]'
    )
    upload_controls = [
        node
        for node in document.tree.css(
            "main button, main label, [data-product-root] button, [data-product-root] label"
        )
        if re.search(r"(?:upload|select)\s+(?:your\s+)?photo\b", node.text(strip=True), re.I)
    ]
    if upload is not None or upload_controls:
        return PersonalizationSchema(
            has_personalization=True,
            has_photo_upload=True,
            is_prompt_eligible=False,
            personalization_kind="photo_upload",
            coverage=Coverage.PARTIAL,
            fields=[
                PersonalizationField(key="upload_photo", label_raw="Upload Photo", type="file")
            ],
        )
    raw = document.value("form")
    if raw:
        ids = (
            [document.html_evidence("personalization.has_personalization", raw, "form")]
            if attach_evidence
            else []
        )
        return PersonalizationSchema(has_personalization=True, evidence_ids=ids)
    detected = _detect_static_provider(document)
    if detected:
        provider, locator = detected
        ids = (
            [
                document.add_evidence(
                    "personalization.has_personalization",
                    f"provider:{provider}",
                    locator,
                )
            ]
            if attach_evidence
            else []
        )
        document.note(
            "personalization",
            f"dynamic_provider:{provider}",
            f"Personalization options are rendered dynamically by {provider} JS; not embedded in static HTML",
            locator,
        )
        return PersonalizationSchema(
            has_personalization=True,
            coverage=Coverage.NOT_ATTEMPTED,
            unexplored_paths=[f"dynamic_provider:{provider}"],
            evidence_ids=ids,
        )
    return PersonalizationSchema(has_personalization=None, evidence_ids=[])


def gallery(document: Document) -> list[ImageMeta]:
    images: list[ImageMeta] = []
    seen: set[str] = set()
    for node in document.nodes("gallery"):
        attrs = node.attributes
        # Keep the exact declared CDN rendition; a srcset-only image uses its first entry.
        raw = attrs.get("data-src") or attrs.get("src")
        if not raw:
            srcset = attrs.get("srcset") or attrs.get("data-srcset")
            entries = [part.strip().split() for part in (srcset or "").split(",")]
            raw = next((entry[0] for entry in entries if entry), None)
        if not raw or urlsplit(raw).scheme not in {"", "http", "https"}:
            continue
        url = normalize_url(raw, document.result.final_url)
        if url in seen:
            continue
        seen.add(url)
        index = len(images)
        evidence_id = document.html_evidence(f"images[{index}]", node.html, "gallery")
        images.append(
            ImageMeta(
                source_url=url,
                position=index + 1,
                alt_text=attrs.get("alt") or None,
                width=parse_count(attrs.get("width")),
                height=parse_count(attrs.get("height")),
                image_role=ImageRole.HERO if index == 0 else ImageRole.UNKNOWN,
                download_status=DownloadStatus.METADATA_ONLY,
                captured_at=document.result.fetched_at,
                evidence_id=evidence_id,
            )
        )
    return images


_SIZE_RE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:x\s*\d+(?:[.,]\d+)?\s*)?(?:mm|cm|in|inch|inches|\")\b", re.I
)


def _variants_from_teeinblue(document: Document, currency: str | None) -> list[ExtractedVariant]:
    tpd = document.value("teeinblue_product_data")
    if not tpd:
        return []
    result: list[ExtractedVariant] = []
    seen: set[str] = set()
    for raw_obj in re.findall(r"\.\.\.\((\{.*?\})\),\s*\n", tpd):
        try:
            data = json.loads(raw_obj)
        except ValueError:
            continue
        if not isinstance(data, dict) or "id" not in data:
            continue
        external_id = str(data["id"])
        if external_id in seen:
            continue
        seen.add(external_id)
        options: dict[str, str] = {}
        size: str | None = None
        for idx in (1, 2, 3):
            opt_val = text_value(data.get(f"option{idx}"))
            if opt_val:
                options[f"option{idx}"] = opt_val
                if size is None and _SIZE_RE.search(opt_val):
                    size = opt_val
        price_cents = data.get("price")
        compare_cents = data.get("compare_at_price")
        evidence_id = document.add_evidence(
            f"variants[{len(result)}]",
            raw_obj[:500],
            "script#teeinblue-product-data",
        )
        result.append(
            ExtractedVariant(
                external_variant_id=external_id,
                variant_key=external_id,
                title=text_value(data.get("title")),
                sku=text_value(data.get("sku")),
                size=size,
                options=options,
                price=(Decimal(price_cents) / Decimal(100)).quantize(Decimal("0.01"))
                if isinstance(price_cents, int) and not isinstance(price_cents, bool)
                else None,
                compare_at_price=(
                    (Decimal(compare_cents) / Decimal(100)).quantize(Decimal("0.01"))
                    if isinstance(compare_cents, int) and not isinstance(compare_cents, bool)
                    else None
                ),
                currency=currency,
                available=data.get("available")
                if isinstance(data.get("available"), bool)
                else None,
                evidence_ids=[evidence_id],
            )
        )
    return result


def shopify_product(document: Document) -> dict[str, Any]:
    """Read embedded Shopify product JSON without executing storefront scripts."""
    decoder = json.JSONDecoder()
    for script in document.tree.css("script"):
        raw = script.text().strip()
        candidates = [raw] if raw.startswith("{") else []
        for match in re.finditer(r"(?:product|productData)\s*[:=]\s*(?=\{)", raw):
            candidates.append(raw[match.end() :])
        for candidate in candidates:
            try:
                data, _ = decoder.raw_decode(candidate)
            except ValueError:
                continue
            if isinstance(data, dict):
                product = data.get("product", data)
                if isinstance(product, dict) and ("variants" in product or "tags" in product):
                    return product
    return {}


def product_tags(document: Document, data: dict[str, Any]) -> list[str]:
    raw = data.get("tags") or []
    tags = raw.split(",") if isinstance(raw, str) else raw if isinstance(raw, list) else []
    for script in document.tree.css("script"):
        match = re.search(r'["\']tags["\']\s*:\s*(\[[^\]]*\])', script.text())
        if match:
            try:
                tags.extend(json.loads(match.group(1)))
            except ValueError:
                pass
    tags.extend(
        node.text(strip=True) for node in document.tree.css("[data-product-tag], .product-tags a")
    )
    return list(dict.fromkeys(str(tag).strip() for tag in tags if str(tag).strip()))


def shopify_variants(document: Document, currency: str | None) -> list[ExtractedVariant]:
    data = shopify_product(document)
    names = [str(o.get("name")) if isinstance(o, dict) else str(o) for o in data.get("options", [])]
    result = []
    for variant in data.get("variants") or []:
        if not isinstance(variant, dict) or not variant.get("id"):
            continue
        options = {name: variant.get(f"option{i + 1}") for i, name in enumerate(names)}
        size = next((str(v) for k, v in options.items() if k.lower() == "size" and v), None)
        if size is None:
            size = next(
                (
                    str(variant[f"option{i}"])
                    for i in (1, 2, 3)
                    if variant.get(f"option{i}") and _SIZE_RE.search(str(variant[f"option{i}"]))
                ),
                None,
            )
        result.append(
            ExtractedVariant(
                external_variant_id=str(variant["id"]),
                variant_key=str(variant["id"]),
                title=variant.get("title"),
                sku=variant.get("sku"),
                size=size,
                options=options,
                price=Decimal(str(variant["price"])) / 100
                if variant.get("price") is not None
                else None,
                compare_at_price=Decimal(str(variant["compare_at_price"])) / 100
                if variant.get("compare_at_price") is not None
                else None,
                currency=currency,
                available=variant.get("available"),
                is_best_seller=bool(variant.get("is_best_seller"))
                or "best seller" in str(variant.get("title", "")).lower(),
            )
        )
    return result


def variants(
    document: Document, currency: str | None, locale: str | None
) -> list[ExtractedVariant]:
    result: list[ExtractedVariant] = []
    seen: set[str] = set()
    for node in document.nodes("variants"):
        attrs = node.attributes
        external_id, size = attrs.get("data-variant-id"), attrs.get("data-size")
        if not external_id and not size:
            document.note(
                "variants", "missing_variant_identity", "Variant has no ID or observed options"
            )
            continue
        key = external_id or f"size:{size}"
        if key in seen:
            continue
        seen.add(key)
        evidence_id = document.html_evidence(f"variants[{len(result)}]", node.html, "variants")
        available_raw = attrs.get("data-available")
        result.append(
            ExtractedVariant(
                external_variant_id=external_id,
                variant_key=key,
                title=node.text(strip=True) or None,
                sku=attrs.get("data-sku"),
                size=size,
                options={"size": size} if size else {},
                price=parse_decimal(attrs.get("data-price"), locale),
                compare_at_price=parse_decimal(attrs.get("data-compare-price"), locale),
                currency=currency_code(attrs.get("data-currency")) or currency,
                is_best_seller=attrs.get("data-best-seller") == "true"
                or "best seller" in node.text().lower(),
                available=available_raw == "true" if available_raw in {"true", "false"} else None,
                evidence_ids=[evidence_id],
            )
        )
    return (
        result
        or shopify_variants(document, currency)
        or _variants_from_teeinblue(document, currency)
    )


def extract(document: Document, requested_url: str) -> ExtractedProduct:
    source_url = normalize_url(requested_url)
    canonical_raw = document.value("canonical")
    canonical = normalize_url(canonical_raw or document.result.final_url, document.result.final_url)
    document.add_evidence(
        "source_url",
        requested_url,
        "FetchResult/request URL",
        EvidenceMethod.FIXTURE
        if document.context.data_origin == "fixture"
        else EvidenceMethod.HTML,
    )
    document.add_evidence(
        "canonical_url",
        canonical_raw or document.result.final_url,
        'link[rel="canonical"] or FetchResult.final_url',
    )
    blocks = [node.text() for node in document.nodes("json_ld")]
    selected, warnings = select_product(blocks, [canonical, document.result.final_url, source_url])
    for warning in warnings:
        document.note("json_ld", warning.split(":", 1)[0], warning)
    data: dict[str, JsonValue] = selected.data if selected else {}
    path = selected.path if selected else "json_ld"
    chosen_sources: dict[str, tuple[str, EvidenceMethod]] = {}

    def merge(
        field: str,
        candidates: list[tuple[object, str, EvidenceMethod]],
        parse: Callable[[object], T | None],
    ) -> T | None:
        values: list[T] = []
        for raw, locator, method in candidates:
            if raw is None:
                continue
            value = parse(raw)
            document.add_evidence(field, raw, locator, method)
            if value is None:
                document.note(
                    field,
                    "invalid_value",
                    f"Could not parse observed value: {str(raw)[:100]}",
                    locator,
                )
            else:
                chosen_sources.setdefault(field, (locator, method))
                values.append(value)
        if values and any(value != values[0] for value in values[1:]):
            document.note(
                field,
                "conflicting_values",
                "Sources disagree; retained JSON-LD > metadata > HTML priority",
            )
        return values[0] if values else None

    def html_candidate(key: str) -> tuple[object, str, EvidenceMethod]:
        return document.value(key), document.registry.rules[key].selector, EvidenceMethod.HTML

    def json_candidate(value: JsonValue, suffix: str) -> tuple[object, str, EvidenceMethod]:
        return value, f"{path}.{suffix}", EvidenceMethod.JSON_LD

    def clean_text(value: object) -> str | None:
        return " ".join(HTMLParser(str(value)).text(separator=" ", strip=True).split()) or None

    title = merge(
        "title",
        [
            json_candidate(data.get("name"), "name"),
            html_candidate("og_title"),
            html_candidate("title"),
        ],
        clean_text,
    )
    description_raw = document.value("description")
    description_text = merge(
        "description_text",
        [
            json_candidate(data.get("description"), "description"),
            html_candidate("og_description"),
            html_candidate("meta_description"),
            html_candidate("description"),
        ],
        clean_text,
    )
    if description_raw:
        document.html_evidence("description_raw", description_raw, "description")
    external_id = text_value(data.get("productID"))
    if external_id:
        document.add_evidence(
            "external_product_id", external_id, f"{path}.productID", EvidenceMethod.JSON_LD
        )
    brand = data.get("brand")
    vendor_raw = brand.get("name") if isinstance(brand, dict) else brand
    vendor = text_value(vendor_raw)
    if vendor:
        document.add_evidence("vendor", vendor, f"{path}.brand", EvidenceMethod.JSON_LD)
    market_context = observed_market_context(document, source_url)
    locale = market_context.locale
    offers = data.get("offers")
    if isinstance(offers, list):
        offers = next((offer for offer in offers if isinstance(offer, dict)), None)
    offer_data = offers if isinstance(offers, dict) else {}
    offer_path = "offers[0]" if isinstance(data.get("offers"), list) else "offers"
    currency = merge(
        "market_signals.currency",
        [
            json_candidate(offer_data.get("priceCurrency"), f"{offer_path}.priceCurrency"),
            html_candidate("og_currency"),
            html_candidate("currency"),
        ],
        lambda raw: currency_code(str(raw)),
    )
    if currency is None:
        currency = currency_code(document.value("price"))
        if currency:
            document.html_evidence("market_signals.currency", document.value("price"), "price")
    market_context.currency = currency
    document.add_evidence(
        "market_context",
        market_context.model_dump(exclude_none=True),
        "request query and html[lang] and observed price currency",
    )
    signals = MarketSignals(
        currency=currency,
        market_context=market_context,
        captured_at=document.result.fetched_at,
        crawl_run_id=document.context.crawl_run_id,
    )

    def parse_money(raw: object) -> Decimal | None:
        return parse_decimal(str(raw), locale)

    signals.price = merge(
        "market_signals.price",
        [
            json_candidate(offer_data.get("price"), f"{offer_path}.price"),
            html_candidate("og_price"),
            html_candidate("price"),
        ],
        parse_money,
    )
    signals.compare_at_price = merge(
        "market_signals.compare_at_price", [html_candidate("compare_at_price")], parse_money
    )
    availability = text_value(offer_data.get("availability"))
    if availability:
        suffix = availability.rsplit("/", 1)[-1]
        signals.available = (
            True
            if suffix == "InStock"
            else False
            if suffix in {"OutOfStock", "SoldOut", "Discontinued"}
            else None
        )
        document.add_evidence(
            "market_signals.available",
            availability,
            f"{path}.{offer_path}.availability",
            EvidenceMethod.JSON_LD,
        )
    aggregate = data.get("aggregateRating")
    rating = aggregate if isinstance(aggregate, dict) else {}
    for key, json_key, html_keys in (
        ("rating_value", "ratingValue", ("jdgm_rating", "rating")),
        ("review_count", "reviewCount", ("jdgm_review_count", "review_count")),
        ("rating_count", "ratingCount", ("rating_count",)),
    ):
        candidates = [
            json_candidate(rating.get(json_key), f"aggregateRating.{json_key}"),
            *(html_candidate(hk) for hk in html_keys),
        ]
        if key == "rating_value":
            signals.rating_value = merge(
                f"market_signals.{key}", candidates, lambda raw: parse_decimal(str(raw), locale)
            )
        elif key == "review_count":
            signals.review_count = merge(
                f"market_signals.{key}", candidates, lambda raw: parse_count(str(raw))
            )
        else:
            signals.rating_count = merge(
                f"market_signals.{key}", candidates, lambda raw: parse_count(str(raw))
            )
    if any(
        value is not None
        for value in [signals.rating_value, signals.review_count, signals.rating_count]
    ):
        signals.rating_scope = RatingScope.PRODUCT
        document.add_evidence(
            "market_signals.rating_scope",
            "product",
            f"{path}.aggregateRating or [data-product-root] scoped rating selectors",
        )
    for node in document.nodes("badges"):
        raw = node.text(separator=" ", strip=True)
        if raw:
            document.html_evidence(f"market_signals.badges[{len(signals.badges)}]", raw, "badges")
            signals.badges.append(raw)
    for node in document.nodes("sales_claims"):
        raw = node.text(separator=" ", strip=True)
        match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kKmM]?)\+\s+bought in past month", raw)
        evidence_id = document.html_evidence(
            f"market_signals.sales_signals[{len(signals.sales_signals)}]", raw, "sales_claims"
        )
        multiplier = {"": 1, "k": 1000, "m": 1000000}
        signals.sales_signals.append(
            SalesSignal(
                type="displayed_purchase_claim",
                raw_text=raw,
                lower_bound=int(Decimal(match.group(1)) * multiplier[match.group(2).lower()])
                if match
                else None,
                period_days=30 if match else None,
                evidence_id=evidence_id,
            )
        )
    for node in document.nodes("social_proof_widget"):
        min_val = node.attributes.get("data-min-value")
        max_val = node.attributes.get("data-max-value")
        document.note(
            "market_signals.sales_signals",
            f"social_proof_randomized(min={min_val},max={max_val})",
            "Client-side randomized social-proof widget ignored; not a real sales claim",
            ".social-proof-block[data-template-text]",
        )
    observed_variants = variants(document, currency, locale)
    for variant in observed_variants:
        if variant.size:
            for node in document.tree.css(
                ".tee-option--size label, .tee-option--size .tee-radio, [data-variant], .product-form__input label, option"
            ):
                text = " ".join(node.text(separator=" ", strip=True).split())
                if variant.size.lower() in text.lower() and re.search(r"best\s*seller", text, re.I):
                    variant.is_best_seller = True
    # Parse specs from the selected description; use full HTML description when JSON-LD/OG is shorter.
    use_raw_html = bool(
        description_raw
        and (
            clean_text(description_raw) == description_text
            or len(clean_text(description_raw) or "") > len(description_text or "")
        )
    )
    spec_text = (
        HTMLParser(description_raw).text(separator="\n", strip=True)
        if use_raw_html and description_raw
        else description_text
    )
    spec_source = (
        (document.registry.rules["description"].selector, EvidenceMethod.HTML)
        if description_raw and clean_text(description_raw) != description_text and use_raw_html
        else chosen_sources.get("description_text", ("description", EvidenceMethod.HTML))
    )
    highlights_text = "\n".join(
        node.text(separator=" ", strip=True)
        for node in document.nodes("product_highlights")
        if node.text(strip=True)
    )
    spec = parse_specs(
        spec_text,
        document,
        [variant.size for variant in observed_variants if variant.size],
        source_locator=spec_source[0],
        source_method=spec_source[1],
        extra_text="\n".join(part for part in (description_text, highlights_text) if part),
        product_type_hints=[
            title,
            text_value(data.get("category")),
            *(text_value(variant.options.get("option1")) for variant in observed_variants),
        ],
    )
    type_evidence = spec.field_evidence.get("product_type")
    source_product_type = text_value(type_evidence.raw_value) if type_evidence else None
    if source_product_type:
        locator, method = chosen_sources.get(
            "description_text", ("description", EvidenceMethod.HTML)
        )
        document.add_evidence("source_product_type", source_product_type, locator, method)
    images = gallery(document)
    shopify = shopify_product(document)
    tags = product_tags(document, shopify)
    title = title or text_value(shopify.get("title"))
    description_text = description_text or clean_text(shopify.get("description") or "")
    thumbnail_raw = document.value("og_image") if "og_image" in document.registry.rules else None
    thumbnail_url = (
        images[0].source_url
        if images
        else normalize_url(thumbnail_raw, source_url)
        if thumbnail_raw
        else None
    )
    if not images:
        raw_images = (
            shopify.get("images") or data.get("image") or ([thumbnail_url] if thumbnail_url else [])
        )
        if isinstance(raw_images, str):
            raw_images = [raw_images]
        if not isinstance(raw_images, list):
            raw_images = []
        for i, raw_image in enumerate(raw_images):
            raw_image = raw_image.get("src") if isinstance(raw_image, dict) else raw_image
            if isinstance(raw_image, str):
                images.append(
                    ImageMeta(
                        source_url=normalize_url(raw_image, source_url),
                        position=i + 1,
                        image_role=ImageRole.HERO if i == 0 else ImageRole.UNKNOWN,
                    )
                )
        thumbnail_url = images[0].source_url if images else thumbnail_url
    schema = personalization(document)
    if schema.has_personalization:
        if document.value("form"):
            document.html_evidence("has_personalization", True, "form")
        else:
            detected = _detect_static_provider(document)
            document.add_evidence(
                "has_personalization",
                True,
                detected[1] if detected else "static provider detection",
            )
    handle = product_handle(canonical)
    if handle:
        document.add_evidence("handle", canonical, "canonical URL /products/<handle>")
    missing = [
        key
        for key, value in (
            ("identity", handle or external_id),
            ("title", title),
            ("market_signals.price", signals.price),
            ("images", images),
            ("description_text", description_text),
        )
        if value is None or value == []
    ]
    for field in missing:
        document.note(field, "missing_field", "Required field was not observed in this document")
    for field, value in (
        ("market_signals.currency", signals.currency),
        ("market_signals.rating_value", signals.rating_value),
        ("market_signals.review_count", signals.review_count),
        ("physical_spec.material", spec.material),
        ("physical_spec.shape", spec.shape),
    ):
        if value is None:
            document.note(
                field, "not_observed", "No value observed in matched structured data or scoped HTML"
            )
    signals.evidence_ids = [
        item.id
        for item in document.evidence
        if item.field_path and item.field_path.startswith("market_signals.")
    ]
    status = (
        ExtractionStatus.FAILED
        if "identity" in missing
        else ExtractionStatus.PARTIAL
        if missing
        else ExtractionStatus.COMPLETE
    )
    return ExtractedProduct(
        source_url=source_url,
        canonical_url=canonical,
        external_product_id=external_id,
        handle=handle,
        title=title,
        description_text=description_text,
        description_raw=description_raw,
        vendor=vendor,
        source_product_type=source_product_type,
        tags=tags,
        product_tags=tags,
        thumbnail_url=thumbnail_url,
        market_context=market_context,
        variants=observed_variants,
        images=images,
        market_signals=signals,
        physical_spec=spec,
        personalization=schema,
        has_personalization=schema.has_personalization,
        evidence=document.evidence,
        diagnostics=document.diagnostics,
        missing_fields=missing,
        extraction_status=status,
        data_origin=document.context.data_origin,
        parser_version=document.context.parser_version,
        selector_version=document.context.selector_version,
    )
