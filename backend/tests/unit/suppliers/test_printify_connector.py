"""Official payload shapes with SYNTHETIC data; no live HTTP."""

import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from app.core.settings import Settings
from app.crawlers.base.url_guard import UrlGuard
from app.suppliers.connectors.base import (
    ConnectorError,
    PrintifyBlueprint,
    PrintifyProvider,
    PrintifyVariant,
    SizeGuide,
)
from app.suppliers.connectors.mapping import map_variant
from app.suppliers.connectors.printify import PrintifyConnector
from app.suppliers.link_resolver import resolve_link

FIXTURES = Path(__file__).parents[2] / "fixtures/printify"


def payload(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def settings(**kwargs):
    return Settings(
        printify_api_token="SYNTHETIC-secret-never-log",
        printify_min_delay_seconds=0,
        printify_max_delay_seconds=0,
        **kwargs,
    )


async def no_sleep(seconds):
    pass


async def test_catalog_endpoints_headers_and_raw_evidence():
    paths = []

    def handle(request):
        paths.append(str(request.url))
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer SYNTHETIC-secret-never-log"
        assert request.headers["User-Agent"] == "PodNexus/0.1"
        path = request.url.path
        name = (
            "blueprints"
            if path.endswith("blueprints.json")
            else "providers"
            if path.endswith("print_providers.json")
            else "variants"
            if path.endswith("variants.json")
            else "size_guide"
            if path.endswith("size_guide.json")
            else "detail"
        )
        return httpx.Response(200, json=payload(name))

    async with PrintifyConnector(settings(), transport=httpx.MockTransport(handle)) as connector:
        assert len(await connector.list_blueprints()) == 3
        blueprint = await connector.blueprint(990001)
        assert blueprint.model_extra["brand"] == "Generic brand"
        assert len(await connector.providers(990001)) == 1
        assert len(await connector.variants(990001, 990101)) == 2
        assert (await connector.size_guide(990001)).sizes == ['3" x 3"']
        assert connector.requests == 5
    assert paths[-2].endswith("?show-out-of-stock=1")


@pytest.mark.parametrize(
    "status,code,retryable,count",
    [
        (401, "BLOCKED_NO_CREDENTIALS", False, 1),
        (403, "BLOCKED_NO_CREDENTIALS", False, 1),
        (429, "printify_rate_limited", True, 6),
        (503, "printify_unavailable", True, 4),
        (404, "printify_not_found", False, 1),
        (400, "printify_http_error", False, 1),
    ],
)
async def test_bounded_errors_and_secret_redaction(status, code, retryable, count, caplog):
    async with PrintifyConnector(
        settings(),
        transport=httpx.MockTransport(
            lambda _: httpx.Response(status, text="SYNTHETIC-secret-never-log")
        ),
        sleep=no_sleep,
        rng=random.Random(7),
    ) as connector:
        with pytest.raises(ConnectorError) as raised:
            await connector.list_blueprints()
        assert (raised.value.code, raised.value.retryable, connector.requests) == (
            code,
            retryable,
            count,
        )
        assert "SYNTHETIC-secret-never-log" not in str(raised.value) + caplog.text


@pytest.mark.parametrize("status", [429, 503])
async def test_backoff_then_success(status):
    delays = []
    calls = []

    async def sleep(delay):
        delays.append(delay)

    def handle(request):
        calls.append(request)
        return (
            httpx.Response(status, headers={"Retry-After": "7"})
            if len(calls) == 1
            else httpx.Response(200, json=[])
        )

    async with PrintifyConnector(
        settings(), transport=httpx.MockTransport(handle), sleep=sleep, rng=random.Random(9)
    ) as connector:
        assert await connector.list_blueprints() == []
    assert (7 if status == 429 else 1) <= delays[0] <= (8 if status == 429 else 2)


async def test_timeout_retry_invalid_json_and_missing_guide():
    calls = []

    def handle(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadTimeout("secret", request=request)
        return httpx.Response(404)

    async with PrintifyConnector(
        settings(), transport=httpx.MockTransport(handle), sleep=no_sleep
    ) as connector:
        assert (await connector.size_guide(990001)).sizes == []
        assert connector.requests == 2
    async with PrintifyConnector(
        settings(), transport=httpx.MockTransport(lambda _: httpx.Response(200, text="not-json"))
    ) as connector:
        with pytest.raises(ConnectorError, match="printify_invalid_json"):
            await connector.list_blueprints()
    async with PrintifyConnector(
        settings(),
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"unexpected": []})),
    ) as connector:
        with pytest.raises(ConnectorError, match="printify_invalid_payload"):
            await connector.list_blueprints()


async def test_budget_and_missing_credentials_make_no_extra_requests():
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, json=[])

    async with PrintifyConnector(
        settings(printify_max_requests_per_sync=1), transport=httpx.MockTransport(handle)
    ) as connector:
        await connector.list_blueprints()
        with pytest.raises(ConnectorError, match="printify_request_budget"):
            await connector.list_blueprints()
    async with PrintifyConnector(Settings(), transport=httpx.MockTransport(handle)) as connector:
        with pytest.raises(ConnectorError, match="BLOCKED_NO_CREDENTIALS"):
            await connector.list_blueprints()
    assert len(calls) == 1


async def test_pacing_and_bounded_concurrency():
    import asyncio

    active = peak = 0
    delays = []

    async def sleep(delay):
        delays.append(delay)

    async def handle(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        active -= 1
        return httpx.Response(200, json=[])

    configured = settings().model_copy(
        update={"printify_min_delay_seconds": 0.5, "printify_max_delay_seconds": 1.5}
    )
    async with PrintifyConnector(
        configured, transport=httpx.MockTransport(handle), sleep=sleep, rng=random.Random(3)
    ) as connector:
        await asyncio.gather(*(connector.list_blueprints() for _ in range(5)))
    assert peak <= configured.printify_max_concurrency
    assert len(delays) == 4 and all(0.5 <= delay <= 1.5 for delay in delays)


def test_mapping_geometry_and_unknown_physical():
    bp = PrintifyBlueprint.model_validate(payload("detail"))
    provider = PrintifyProvider.model_validate(payload("providers")[0])
    variants = [PrintifyVariant.model_validate(v) for v in payload("variants")["variants"]]
    guide = SizeGuide.model_validate(payload("size_guide"))
    row, evidence = map_variant(uuid4(), bp, provider, variants[0], guide, "US")
    assert evidence["geometry_status"] == "verified" and evidence["dpi"]["front"] == pytest.approx(
        {
            "x": 300.0,
            "y": 300.0,
        }
    )
    assert row["dimensions_mm"]["width"] == "76.2"
    assert row["templates"][0]["geometry"]["canvas_w"] == 900
    assert row["templates"][0]["status"] == "verified"
    assert row["templates"][0]["geometry"]["safe"][0]["rect"] == [0.0, 0.0, 1.0, 1.0]
    assert evidence["safe_region_source"] == "full_print_area"
    row, evidence = map_variant(uuid4(), bp, provider, variants[1], SizeGuide(), "US")
    # Official API pixel placeholders are the production spec; mm is optional evidence.
    assert evidence["geometry_status"] == "verified"
    assert evidence["physical_size"] == "not_provided" and evidence["dpi"] == {}
    assert row["dimensions_mm"]["width"] is None and row["unit_cost"] is None
    odd = variants[0].model_copy(deep=True)
    odd.placeholders[0].height = 800
    assert map_variant(uuid4(), bp, provider, odd, guide, "US")[1]["geometry_status"] == "verified"
    unknown = variants[0].model_copy(update={"options": {}, "placeholders": []})
    assert (
        map_variant(uuid4(), bp, provider, unknown, SizeGuide(), "US")[1]["geometry_status"]
        == "unknown"
    )


async def public_resolver(host, port):
    return ["93.184.216.34"]


@pytest.mark.parametrize(
    "status,text,kind",
    [
        (200, "<h1>SYNTHETIC Ceramic Ornament</h1>", "product_detail"),
        (200, "Other title", "candidate_unverified"),
        (404, "SYNTHETIC Ceramic Ornament", "candidate_unverified"),
        (302, "SYNTHETIC Ceramic Ornament", "candidate_unverified"),
    ],
)
async def test_public_link_verified_fallback_and_week_cache(status, text, kind):
    calls = []

    def handle(request):
        calls.append(request)
        assert request.headers["host"] == "printify.com"
        assert "authorization" not in request.headers
        return httpx.Response(status, text=text, headers={"Location": "http://127.0.0.1/secret"})

    now = datetime(2026, 12, 10, tzinfo=UTC)
    kwargs = {
        "transport": httpx.MockTransport(handle),
        "guard": UrlGuard(public_resolver),
        "sleep": no_sleep,
    }
    bp = PrintifyBlueprint.model_validate(payload("detail"))
    result = await resolve_link(bp, now=now, **kwargs)
    assert result["url_kind"] == kind
    assert bool(result["url_verified_at"]) == (kind == "product_detail")
    if kind == "candidate_unverified":
        assert result["product_url"].startswith("https://printify.com/app/products/")
    assert await resolve_link(bp, previous=result, now=now + timedelta(days=6), **kwargs) == result
    assert len(calls) == 1
    await resolve_link(bp, previous=result, now=now + timedelta(days=8), **kwargs)
    assert len(calls) == 2


async def test_public_link_rejects_private_address():
    async def private(host, port):
        return ["127.0.0.1"]

    def handle(request):
        raise AssertionError("must not fetch private address")

    result = await resolve_link(
        PrintifyBlueprint.model_validate(payload("detail")),
        guard=UrlGuard(private),
        transport=httpx.MockTransport(handle),
        sleep=no_sleep,
    )
    assert result["url_kind"] == "candidate_unverified"


async def test_unverified_without_brand_keeps_specific_product_link():
    result = await resolve_link(PrintifyBlueprint(id=12345, title="SYNTHETIC fixture"))
    assert result["product_url"] == "https://printify.com/app/products/12345"
    assert result["url_kind"] == "candidate_unverified"
    assert result["url_evidence"]["warning"] == "supplier_product_link_unverified"


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Unisex Heavy Cotton Tee", "t_shirt"),
        ("Canvas Tote Bag", "tote_bag"),
        ("Men's Swim Trunks (AOP)", "swim_trunks"),
        ("Unisex Heavy Blend Hooded Sweatshirt", "hoodie"),
        ("Accessory Pouch", "toiletry_bag"),
        ("Velveteen Plush Blanket", "blanket"),
        ("Spun Polyester Square Pillow", "pillow"),
        ("Custom Funny Patriotic Men Swim Trunks - Personalized Gifts", "swim_trunks"),
        ("Personalized Toy Poseable Plush Doll", "plush"),
        ("Something Unrelated", None),
    ],
)
def test_classify_title_specific_family_first(title, expected):
    from app.suppliers.connectors.mapping import classify_title

    assert classify_title(title) == expected


def test_blueprint_description_never_decides_the_type():
    from types import SimpleNamespace

    from app.suppliers.connectors.mapping import product_type

    hoodie = SimpleNamespace(title="Zip Hoodie", description="Softer than your favourite tee.")
    assert product_type(hoodie) == "hoodie"  # type: ignore[arg-type]


def test_cut_to_design_blank_has_custom_shape():
    bp = PrintifyBlueprint.model_validate(
        payload("detail") | {"title": "Custom Shaped Ornament", "description": "Acrylic."}
    )
    provider = PrintifyProvider.model_validate(payload("providers")[0])
    variant = PrintifyVariant.model_validate(payload("variants")["variants"][0])
    row, _ = map_variant(uuid4(), bp, provider, variant, SizeGuide(), "US")
    assert row["shape"] == "custom" and row["shape_mode"] == "custom"
    assert row["material"] == "acrylic" and row["product_type"] == "ornament"
    plain = PrintifyBlueprint.model_validate(
        payload("detail") | {"title": "Ceramic Ornament", "description": "Round ornament."}
    )
    row, _ = map_variant(uuid4(), plain, provider, variant, SizeGuide(), "US")
    assert row["shape_mode"] != "custom"


def test_targeted_sync_starts_at_the_named_blueprints():
    from app.suppliers.sync import request_sync

    class FakeSession:
        added: list = []

        def scalar(self, *_a, **_k):
            return None

        def add(self, row):
            self.added.append(row)

        def flush(self):
            pass

    import app.suppliers.registry as registry

    original = registry.supplier
    registry.supplier = lambda *_a, **_k: type("S", (), {"connector": "printify"})()
    try:
        run = request_sync(FakeSession(), uuid4(), trigger="manual", blueprint_ids=[1636, 1636])
    finally:
        registry.supplier = original
    assert run.checkpoint["phase"] == "enrich"
    assert run.checkpoint["blueprints"] == [{"id": 1636}]


def _match(observed, title, options):
    from types import SimpleNamespace

    from app.suppliers.matching import DEFAULT_WEIGHTS, evaluate

    bp = PrintifyBlueprint.model_validate(payload("detail") | {"title": title, "description": ""})
    provider = PrintifyProvider.model_validate(payload("providers")[0])
    variant = PrintifyVariant.model_validate(payload("variants")["variants"][0])
    variant = variant.model_copy(update={"options": options})
    row, evidence = map_variant(uuid4(), bp, provider, variant, SizeGuide(), "US")
    revision = SimpleNamespace(
        id=uuid4(),
        spec={k: v for k, v in row.items() if k != "templates"},
        availability=row["availability"],
        unit_cost=None,
        currency=None,
        external_ids=evidence["external_ids"],
        geometry_status="verified",
        product_url=None,
        url_kind=None,
        url_verified_at=None,
        url_evidence=None,
        market="US",
        approval_status="approved",
    )
    owner = SimpleNamespace(
        id=uuid4(), code="printify", connector="printify", approval_status="approved"
    )
    return evaluate(observed, "US", revision, owner, [], DEFAULT_WEIGHTS)


def test_die_cut_item_never_matches_a_fixed_shape_blank():
    shaped = {"product_type": "ornament", "material": "acrylic", "shape": "custom"}
    circle = _match(shaped, "Ceramic Ornament", {"shape": "Round"})
    codes = {c.field: c.reason_code for c in circle.comparisons}
    assert codes["material"] == "material_incompatible"
    assert codes["shape"] == "shape_incompatible"
    cut = _match(shaped, "Custom Shaped Acrylic Ornament", {"size": "4 inch"})
    codes = {c.field: c.reason_code for c in cut.comparisons}
    assert codes["material"] is None and codes["shape"] is None
    # A round acrylic design can still be printed on a cut-to-shape blank.
    round_item = {"product_type": "ornament", "material": "acrylic", "shape": "circle"}
    adapted = _match(round_item, "Custom Shaped Acrylic Ornament", {"size": "4 inch"})
    assert {c.field: c.reason_code for c in adapted.comparisons}["shape"] == "shape_adaptation"
