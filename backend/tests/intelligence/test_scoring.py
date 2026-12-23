from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from app.intelligence.scoring import (
    PURCHASE_DAILY_CAP,
    SCORING_VERSION,
    comparable_group,
    compute_score,
)
from app.schemas.enums import DataOrigin, OpportunityStatus


def _bundle(
    *,
    source_id: str | None = None,
    product_type: str | None = "ornament",
    country: str = "US",
    currency: str = "USD",
    review_count: int | None = 120,
    prev_review_count: int | None = 100,
    rating_scope: str = "product",
    prev_rating_scope: str = "product",
    elapsed_days: float = 10.0,
    sales_signals: list[dict] | None = None,
    sort_order: str | None = "best-selling",
    position: int | None = 2,
    has_personalization: bool | None = True,
    evidence_quality: float | None = 1.0,
    age_days: float | None = 1.0,
    data_origin: str = DataOrigin.FIXTURE.value,
) -> dict:
    now = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    prev_at = now - timedelta(days=elapsed_days)
    ev_id = str(uuid4())
    context_key = f'["{country}","en-us","{currency}","unknown"]'
    market_context = {"country": country, "locale": "en-US", "currency": currency, "variant": None}
    return {
        "manifest": {
            "schema_version": "1.0",
            "product_id": str(uuid4()),
            "snapshot_id": str(uuid4()),
            "snapshot_captured_at": now.isoformat(),
            "personalization_config_id": None,
            "personalization_hash": None,
            "evidence_ids": [ev_id],
            "images": [],
            "data_origin": data_origin,
            "policy_version": "manifest.v1",
            "diagnostics": [],
        },
        "title": "SYNTHETIC Round Ceramic Ornament",
        "source_id": source_id or "00000000-0000-0000-0000-000000000001",
        "source_domain": "pawfecthouse.com",
        "source_url": "https://pawfecthouse.com/products/synthetic",
        "observed": {"product_type": product_type},
        "observed_basis": {"product_type": "observed"},
        "snapshot": {
            "id": str(uuid4()),
            "captured_at": now.isoformat(),
            "price": "18.99",
            "currency": currency,
            "context_key": context_key,
            "market_context": market_context,
            "review_count": review_count,
            "rating_scope": rating_scope,
            "sales_signals": sales_signals
            if sales_signals is not None
            else [
                {
                    "type": "displayed_purchase_claim",
                    "lower_bound": 300,
                    "period_days": 30,
                    "scope": "product",
                    "verification": "source_displayed_claim",
                    "raw_text": "300+ bought in past month",
                    "evidence_id": ev_id,
                }
            ],
            "evidence_ids": [ev_id],
        },
        "previous_snapshot": {
            "id": str(uuid4()),
            "captured_at": prev_at.isoformat(),
            "price": "18.99",
            "currency": currency,
            "context_key": context_key,
            "market_context": market_context,
            "review_count": prev_review_count,
            "rating_scope": prev_rating_scope,
            "sales_signals": [],
            "evidence_ids": [ev_id],
        }
        if prev_review_count is not None
        else None,
        "personalization": {"has_personalization": has_personalization, "mechanisms": ["text"]}
        if has_personalization is not None
        else None,
        "collection": {
            "id": str(uuid4()),
            "position": position,
            "sort_order": sort_order,
            "context_key": context_key,
            "market_context": market_context,
        }
        if sort_order is not None or position is not None
        else None,
        "evidence_quality": evidence_quality,
        "age_days": age_days,
    }


def _comp(score_dto, name: str):
    return next(c for c in score_dto.components if c.name == name)


def test_deterministic_score_and_merchant_claim_preserved():
    b1 = _bundle()
    b2 = _bundle(
        sales_signals=[
            {
                "type": "displayed_purchase_claim",
                "lower_bound": 600,
                "period_days": 30,
                "scope": "product",
                "verification": "source_displayed_claim",
                "raw_text": "600+ bought in past month",
            }
        ]
    )
    s1 = compute_score(b1, [b1, b2])
    s1_again = compute_score(b1, [b1, b2])
    assert s1 == s1_again
    assert s1.scoring_version == SCORING_VERSION
    assert s1.status == OpportunityStatus.SCORED
    assert s1.coverage == Decimal("1.00")
    pc = _comp(s1, "purchase_claim")
    assert pc.value == Decimal("0.5")
    assert pc.raw["lower_bound"] == 300
    assert pc.raw["period_days"] == 30
    assert pc.raw["scope"] == "product"
    assert "sales" not in pc.raw


def test_purchase_claim_outlier_capped():
    b = _bundle(
        sales_signals=[
            {
                "type": "purchase_claim",
                "lower_bound": 5_000_000,
                "period_days": 1,
                "scope": "product",
                "verification": "source_displayed_claim",
                "raw_text": "5M+ bought yesterday",
            }
        ]
    )
    score = compute_score(b, [b])
    pc = _comp(score, "purchase_claim")
    assert pc.raw["cohort_max"] == str(PURCHASE_DAILY_CAP)
    assert pc.value == Decimal("1")


def test_missing_vs_zero_and_insufficient_evidence_threshold():
    # Zero review growth and false personalization are valid observed zeros, not missing.
    zero_bundle = _bundle(
        review_count=100,
        prev_review_count=100,
        has_personalization=False,
        sales_signals=[],
        sort_order=None,
        position=None,
    )
    # Coverage = review_growth(0.25) + freshness(0.10) + personalization(0.10) + evidence_quality(0.10) = 0.55 < 0.60
    s_low = compute_score(zero_bundle, [zero_bundle])
    assert s_low.coverage == Decimal("0.55")
    assert s_low.status == OpportunityStatus.INSUFFICIENT_EVIDENCE
    assert s_low.score is None
    assert _comp(s_low, "personalization_relevance").value == Decimal("0")
    assert _comp(s_low, "personalization_relevance").missing_reason is None
    assert _comp(s_low, "purchase_claim").value is None
    assert _comp(s_low, "purchase_claim").missing_reason == "no_valid_product_purchase_claim"

    # Missing personalization (None) vs False:
    missing_pers = _bundle(has_personalization=None)
    assert (
        _comp(compute_score(missing_pers, [missing_pers]), "personalization_relevance").value
        is None
    )

    # No demand evidence at all -> insufficient_evidence even if non-demand weights exist.
    no_demand = _bundle(
        sales_signals=[],
        prev_review_count=None,
        sort_order=None,
        position=None,
    )
    s_no_demand = compute_score(no_demand, [no_demand])
    assert s_no_demand.status == OpportunityStatus.INSUFFICIENT_EVIDENCE
    assert s_no_demand.score is None


def test_rating_store_scope_excluded_from_product_demand():
    b = _bundle(rating_scope="store", prev_rating_scope="store")
    s = compute_score(b, [b])
    rg = _comp(s, "review_growth")
    assert rg.value is None
    assert rg.missing_reason == "two_comparable_product_review_snapshots_required"


def test_currency_market_mismatch_creates_separate_comparable_groups():
    us_usd = _bundle(country="US", currency="USD")
    de_eur = _bundle(country="DE", currency="EUR")
    assert comparable_group(us_usd) != comparable_group(de_eur)
    # Even if DE/EUR has a huge purchase claim, US/USD normalizes only within US/USD cohort.
    de_eur_huge = _bundle(
        country="DE",
        currency="EUR",
        sales_signals=[
            {
                "type": "purchase_claim",
                "lower_bound": 9000,
                "period_days": 30,
                "scope": "product",
                "verification": "source_displayed_claim",
                "raw_text": "9000+ bought",
            }
        ],
    )
    score_us = compute_score(us_usd, [us_usd, de_eur_huge])
    assert _comp(score_us, "purchase_claim").value == Decimal("1")


def test_growth_window_rules_and_negative_anomaly():
    neg = _bundle(review_count=90, prev_review_count=100, elapsed_days=5.0)
    rg_neg = _comp(compute_score(neg, [neg]), "review_growth")
    assert rg_neg.value is None
    assert rg_neg.missing_reason == "negative_review_growth_anomaly"

    too_old = _bundle(review_count=150, prev_review_count=100, elapsed_days=45.0)
    rg_old = _comp(compute_score(too_old, [too_old]), "review_growth")
    assert rg_old.value is None
    assert rg_old.missing_reason == "outside_growth_window"

    nonpos = _bundle(review_count=150, prev_review_count=100, elapsed_days=0.0)
    rg_nonpos = _comp(compute_score(nonpos, [nonpos]), "review_growth")
    assert rg_nonpos.value is None
    assert rg_nonpos.missing_reason == "nonpositive_elapsed_time"


def test_collection_rank_requires_known_sort_context():
    unknown_sort = _bundle(sort_order="featured", position=1)
    cr = _comp(compute_score(unknown_sort, [unknown_sort]), "collection_rank")
    assert cr.value is None
    assert cr.missing_reason == "comparable_demand_sort_required"
