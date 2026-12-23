from datetime import UTC, datetime
from uuid import UUID

import pytest

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.browser import PlaywrightBrowserRunner
from app.crawlers.sources.pawfecthouse.adapter import Adapter
from app.schemas.enums import Coverage, DataOrigin, EvidenceMethod
from app.schemas.extraction import DeepCrawlBudget, PersonalizationResult
from app.storage import LocalObjectStore

CAPTURED = datetime(2026, 2, 1, 12, 0, 0, tzinfo=UTC)


def _context() -> ExtractionContext:
    return ExtractionContext(
        source_id=UUID(int=10),
        crawl_run_id=UUID(int=20),
        data_origin=DataOrigin.FIXTURE,
        parser_version="0.2.0",
        selector_version="0.1.0",
    )


def _dynamic_adapter(
    *,
    store: LocalObjectStore | None = None,
    allow_screenshots: bool = False,
    capture_screenshot: bool = False,
) -> Adapter:
    fetcher = FixtureFetcher("pawfecthouse_dynamic", clock=lambda: CAPTURED)
    runner = PlaywrightBrowserRunner(fixture_fetcher=fetcher)
    return Adapter(
        fetcher,
        _context(),
        browser_runner=runner,
        store=store,
        allow_screenshots=allow_screenshots,
        capture_screenshot=capture_screenshot,
    )


@pytest.mark.playwright
async def test_best_friends_matches_handoff_schema_and_evidence():
    adapter = _dynamic_adapter()
    result = await adapter.extract_personalization(
        "https://pawfecthouse.com/products/best-friends-ceramic-ornament",
        DeepCrawlBudget(max_depth=3, max_interactions=15, max_branches=10, timeout_seconds=30),
    )
    assert isinstance(result, PersonalizationResult)
    assert result.schema_version == 1
    assert result.has_personalization is True
    assert result.has_live_preview is True
    assert result.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE
    assert result.captured_at == CAPTURED
    assert result.unexplored_paths == []

    fields = {f.key: f for f in result.fields}
    assert set(fields) == {"people_count", "quote", "person.skin_color", "person.name"}

    assert fields["people_count"].type == "repeater_count"
    assert fields["people_count"].label_raw == "Choose Number Of People"
    assert fields["people_count"].required is True
    assert [o.value_raw for o in fields["people_count"].options] == ["2", "3", "4", "5", "6"]

    assert fields["quote"].type == "select"
    assert fields["quote"].required is True
    assert [o.label_raw for o in fields["quote"].options] == [
        "Besties Forever",
        "Partners In Crime",
        "Soul Sisters",
    ]

    assert fields["person.skin_color"].type == "color_swatch"
    assert fields["person.skin_color"].repeat_by == "people_count"
    assert fields["person.skin_color"].is_repeatable
    assert fields["person.skin_color"].index is None
    assert (fields["person.skin_color"].repeat_min, fields["person.skin_color"].repeat_max) == (
        2,
        6,
    )
    assert len(fields["person.skin_color"].options) == 4

    assert fields["person.name"].type == "text"
    assert fields["person.name"].max_length == 12
    assert fields["person.name"].repeat_by == "people_count"
    assert fields["person.name"].required is True

    # All fields are present across all explored people_count branches; visible_when stays None.
    for f in result.fields:
        assert f.visible_when is None

    # people_count only explored min & max (2 and 6), not 3/4/5.
    assert "people_count=2" in result.observed_paths
    assert "people_count=6" in result.observed_paths
    assert "people_count=3" not in result.observed_paths

    # Evidence items exist for every field with rendered_dom method.
    ev_by_path = {e.field_path: e for e in result.evidence}
    for key in fields:
        assert f"personalization.fields[{key}]" in ev_by_path
        assert ev_by_path[f"personalization.fields[{key}]"].method == EvidenceMethod.RENDERED_DOM


@pytest.mark.playwright
async def test_family_with_pets_branches_hidden_fields_and_file_input():
    adapter = _dynamic_adapter()
    result = await adapter.extract_personalization(
        "https://pawfecthouse.com/products/family-with-pets-2026",
        DeepCrawlBudget(max_depth=3, max_interactions=15, max_branches=12, timeout_seconds=30),
    )
    assert isinstance(result, PersonalizationResult)
    assert result.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE
    fields = {f.key: f for f in result.fields}

    # Branch-revealed and branch-hidden fields have observed visible_when list conditions.
    assert "gender" in fields
    assert fields["gender"].visible_when == {"member_type": ["Human"]}

    assert "beard_style" in fields
    assert fields["beard_style"].visible_when == {"member_type": ["Human"], "gender": ["Man"]}

    assert "pet_breed" in fields
    assert fields["pet_breed"].visible_when == {"member_type": ["Pet"]}

    assert "hairstyle" in fields
    assert fields["hairstyle"].visible_when == {"gender": ["Woman"]}

    # Hidden-until-selected field revealed when quote_mode=custom.
    assert "custom_quote_text" in fields
    assert fields["custom_quote_text"].max_length == 40
    assert fields["custom_quote_text"].visible_when == {"quote_mode": ["custom"]}

    # Fields present in all explored branches stay visible_when=None.
    for shared_key in (
        "people_count",
        "member_type",
        "quote_mode",
        "member.skin_color",
        "member.name",
        "reference_photo",
    ):
        assert fields[shared_key].visible_when is None

    # File input recorded but never used.
    assert "reference_photo" in fields
    assert fields["reference_photo"].type == "file"
    assert fields["reference_photo"].constraints == {"accept": "image/*"}

    # Repeated member fields collapsed with repeat_by.
    assert fields["member.skin_color"].repeat_by == "people_count"
    assert fields["member.name"].repeat_by == "people_count"


@pytest.mark.playwright
async def test_budget_enforcement_produces_partial_coverage():
    adapter = _dynamic_adapter()
    result = await adapter.extract_personalization(
        "https://pawfecthouse.com/products/family-with-pets-2026",
        DeepCrawlBudget(max_depth=3, max_interactions=2, max_branches=10, timeout_seconds=30),
    )
    assert result.coverage == Coverage.PARTIAL
    assert len(result.unexplored_paths) > 0


@pytest.mark.playwright
@pytest.mark.parametrize(
    ("handle", "expected_reason"),
    [
        ("loading-stuck", "form_root_timeout"),
        ("no-personalization", "form_root_missing"),
    ],
)
async def test_loading_or_missing_root_is_failed_never_false(handle, expected_reason):
    adapter = _dynamic_adapter()
    result = await adapter.extract_personalization(
        f"https://pawfecthouse.com/products/{handle}",
        DeepCrawlBudget(max_depth=2, max_interactions=5, max_branches=5, timeout_seconds=0.3),
    )
    assert isinstance(result, PersonalizationResult)
    assert result.has_personalization is None
    assert result.coverage == Coverage.FAILED
    assert result.unexplored_paths == [expected_reason]
    assert len(result.evidence) == 1
    assert result.evidence[0].field_path == "personalization.coverage"


@pytest.mark.playwright
async def test_screenshot_stored_in_object_store_when_allowed_and_requested(tmp_path):
    store = LocalObjectStore(tmp_path / "objects")
    adapter = _dynamic_adapter(store=store, allow_screenshots=True, capture_screenshot=True)
    result = await adapter.extract_personalization(
        "https://pawfecthouse.com/products/best-friends-ceramic-ornament",
        DeepCrawlBudget(max_depth=1, max_interactions=2, max_branches=2, timeout_seconds=15),
    )
    assert isinstance(result, PersonalizationResult)
    shot_ev = [e for e in result.evidence if e.field_path == "personalization.screenshot"]
    assert len(shot_ev) == 1
    assert shot_ev[0].method == EvidenceMethod.RENDERED_DOM
    assert shot_ev[0].raw_excerpt and shot_ev[0].raw_excerpt.startswith("screenshot:sha256/")
    key = shot_ev[0].raw_excerpt.removeprefix("screenshot:")
    assert store.exists(key)
    assert store.get(key).startswith(b"\x89PNG")


@pytest.mark.playwright
async def test_build_adapter_fixture_and_guarded_wrapper():
    from app.crawlers.base.errors import PolicyBlocked
    from app.crawlers.sources.pawfecthouse import build_adapter
    from app.jobs.worker import GuardedFetcher

    fetcher = FixtureFetcher("pawfecthouse_dynamic", clock=lambda: CAPTURED)
    adapter = build_adapter(fetcher, _context())
    assert isinstance(adapter.browser_runner, PlaywrightBrowserRunner)
    assert adapter.allow_screenshots is False

    result = await adapter.extract_personalization(
        "https://pawfecthouse.com/products/best-friends-ceramic-ornament",
        DeepCrawlBudget(max_depth=2, max_interactions=5, max_branches=5, timeout_seconds=15),
    )
    assert result.coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE

    def stopped() -> None:
        raise PolicyBlocked("run stopped")

    guarded = GuardedFetcher(fetcher, stopped)
    guarded_adapter = build_adapter(guarded, _context())
    with pytest.raises(PolicyBlocked, match="run stopped"):
        await guarded_adapter.extract_personalization(
            "https://pawfecthouse.com/products/best-friends-ceramic-ornament",
            DeepCrawlBudget(),
        )


async def test_build_adapter_live_inherits_policy_without_eager_call(monkeypatch):
    from app.core.settings import Settings
    from app.crawlers.base.access import SourcePolicy
    from app.crawlers.base.errors import AccessDenied
    from app.crawlers.base.fetcher import HttpFetcher
    from app.crawlers.sources.pawfecthouse import build_adapter

    def fail_launch(*args, **kwargs):
        raise AssertionError("Browser must not be launched for pending source")

    monkeypatch.setattr("app.crawlers.browser.runner.async_playwright", fail_launch)

    calls = 0

    def policy_provider() -> SourcePolicy:
        nonlocal calls
        calls += 1
        return SourcePolicy(allowed_hosts=["pawfecthouse.com"])

    http = HttpFetcher(Settings(crawl_live_enabled=False), policy_provider)
    live_ctx = ExtractionContext(
        source_id=UUID(int=10),
        crawl_run_id=UUID(int=20),
        data_origin=DataOrigin.AUTHORIZED_LIVE,
        parser_version="0.2.0",
        selector_version="0.1.0",
    )
    adapter = build_adapter(http, live_ctx)
    assert calls == 0
    assert isinstance(adapter.browser_runner, PlaywrightBrowserRunner)
    assert adapter.allow_screenshots is False
    with pytest.raises(AccessDenied, match="disabled"):
        await adapter.extract_personalization(
            "https://pawfecthouse.com/products/best-friends-ceramic-ornament",
            DeepCrawlBudget(),
        )
    assert calls == 1
