"""Transparent score.v1: nullable demand, weighted coverage, comparable cohorts."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.intelligence.manifests import load_bundle
from app.models import AnalysisInputManifest, MarketOpportunityScore
from app.schemas.enums import OpportunityStatus
from app.schemas.intelligence import OpportunityScoreV1, ScoreComponentV1
from app.storage import ObjectStore

SCORING_VERSION = "score.v1"
WEIGHTS = {
    "purchase_claim": Decimal("0.30"),
    "review_growth": Decimal("0.25"),
    "collection_rank": Decimal("0.15"),
    "freshness": Decimal("0.10"),
    "personalization_relevance": Decimal("0.10"),
    "evidence_quality": Decimal("0.10"),
}
PURCHASE_DAILY_CAP = Decimal(1000)
REVIEW_DAILY_CAP = Decimal(100)
WINDOW_DAYS = 30


def raw_components(
    bundle: dict[str, Any],
) -> dict[str, tuple[Decimal | None, dict[str, Any], str | None]]:
    result: dict[str, tuple[Decimal | None, dict[str, Any], str | None]] = {}
    snapshot = bundle.get("snapshot") or {}
    claims = []
    for signal in snapshot.get("sales_signals", []):
        lower, period = signal.get("lower_bound"), signal.get("period_days")
        if (
            signal.get("scope") == "product"
            and isinstance(lower, int)
            and lower >= 0
            and isinstance(period, int)
            and period > 0
            and signal.get("verification") == "source_displayed_claim"
            and signal.get("type")
            in {"displayed_purchase_claim", "purchase_claim", "purchase", "purchased", "sold_claim"}
        ):
            claims.append((Decimal(lower) / period, signal))
    if claims:
        rate, signal = max(claims, key=lambda c: c[0])
        result["purchase_claim"] = (
            min(rate, PURCHASE_DAILY_CAP),
            {
                "lower_bound": signal["lower_bound"],
                "period_days": signal["period_days"],
                "scope": signal["scope"],
                "verification": "source_displayed_claim",
                "daily_cap": str(PURCHASE_DAILY_CAP),
            },
            None,
        )
    else:
        result["purchase_claim"] = (None, {}, "no_valid_product_purchase_claim")
    prior = bundle.get("previous_snapshot") or {}
    reason = "two_comparable_product_review_snapshots_required"
    growth = None
    growth_raw: dict[str, Any] = {}
    if (
        snapshot.get("rating_scope") == prior.get("rating_scope") == "product"
        and snapshot.get("context_key") == prior.get("context_key")
        and snapshot.get("currency") == prior.get("currency")
        and snapshot.get("review_count") is not None
        and prior.get("review_count") is not None
    ):
        days = (
            datetime.fromisoformat(snapshot["captured_at"])
            - datetime.fromisoformat(prior["captured_at"])
        ).total_seconds() / 86400
        delta = snapshot["review_count"] - prior["review_count"]
        growth_raw = {
            "delta": delta,
            "elapsed_days": days,
            "scope": "product",
            "definition": "review_count",
            "previous_snapshot_id": prior["id"],
        }
        if days <= 0:
            reason = "nonpositive_elapsed_time"
        elif days > WINDOW_DAYS:
            reason = "outside_growth_window"
        elif delta < 0:
            reason = "negative_review_growth_anomaly"
        else:
            growth = min(Decimal(delta) / Decimal(str(days)), REVIEW_DAILY_CAP)
            reason = ""
    result["review_growth"] = (growth, growth_raw, reason or None)
    collection = bundle.get("collection") or {}
    rank = collection.get("position")
    known_sort = collection.get("sort_order") in {
        "best-selling",
        "best_selling",
        "bestselling",
        "sales-descending",
    }
    matching_context = collection.get("market_context") == snapshot.get("market_context")
    result["collection_rank"] = (
        Decimal(1) / rank
        if known_sort and matching_context and isinstance(rank, int) and rank > 0
        else None,
        {
            "position": rank,
            "sort_order": collection.get("sort_order"),
            "observation_id": collection.get("id"),
        },
        None
        if known_sort and matching_context and isinstance(rank, int) and rank > 0
        else "comparable_demand_sort_required",
    )
    age = bundle.get("age_days")
    result["freshness"] = (
        max(Decimal(0), Decimal(1) - Decimal(str(age)) / WINDOW_DAYS) if age is not None else None,
        {"age_days": age},
        None if age is not None else "missing_snapshot",
    )
    personalization = bundle.get("personalization") or {}
    known = personalization.get("has_personalization")
    result["personalization_relevance"] = (
        Decimal(int(known)) if isinstance(known, bool) else None,
        {"has_personalization": known},
        None if isinstance(known, bool) else "not_observed",
    )
    quality = bundle.get("evidence_quality")
    result["evidence_quality"] = (
        Decimal(str(quality)) if quality is not None else None,
        {},
        None if quality is not None else "no_evidence",
    )
    return result


def comparable_group(bundle: dict[str, Any]) -> tuple[object, ...]:
    snapshot = bundle.get("snapshot") or {}
    captured = snapshot.get("captured_at")
    # Fixed UTC calendar windows ensure order-independent, bounded comparisons.
    window = (
        int(datetime.fromisoformat(captured).timestamp() // (WINDOW_DAYS * 86400))
        if captured
        else None
    )
    return (
        bundle["source_id"],
        bundle["observed"].get("product_type"),
        snapshot.get("context_key"),
        snapshot.get("currency"),
        bundle["manifest"]["data_origin"],
        window,
    )


def compute_score(bundle: dict[str, Any], peers: list[dict[str, Any]]) -> OpportunityScoreV1:
    raw = raw_components(bundle)
    cohort = [p for p in peers if comparable_group(p) == comparable_group(bundle)]
    maxima = {
        name: Decimal(bundle["normalization_maxima"][name])
        if name in bundle.get("normalization_maxima", {})
        else max([raw_components(p)[name][0] or Decimal(0) for p in cohort] + [value or Decimal(0)])
        for name, (value, _, _) in raw.items()
    }
    components = []
    evidence = bundle["manifest"]["evidence_ids"]
    for name, weight in WEIGHTS.items():
        value, details, reason = raw[name]
        if name in {"purchase_claim", "review_growth"} and value is not None:
            maximum = maxima[name]
            details = details | {
                "cohort_max": str(maximum),
                "window_days": WINDOW_DAYS,
                "group": list(comparable_group(bundle)),
            }
            value = value / maximum if maximum else Decimal(0)
        components.append(
            ScoreComponentV1(
                name=name,
                weight=weight,
                value=value,
                raw=details,
                evidence_ids=evidence if value is not None else [],
                missing_reason=reason,
            )
        )
    coverage = sum((c.weight for c in components if c.value is not None), Decimal(0))
    demand = any(
        raw[name][0] is not None for name in ("purchase_claim", "review_growth", "collection_rank")
    )
    sufficient = coverage >= Decimal("0.60") and demand
    score = (
        sum((c.weight * c.value for c in components if c.value is not None), Decimal(0)) / coverage
        if sufficient
        else None
    )
    return OpportunityScoreV1(
        scoring_version=SCORING_VERSION,
        components=components,
        score=score.quantize(Decimal("0.0001")) if score is not None else None,
        coverage=coverage,
        status=OpportunityStatus.SCORED if sufficient else OpportunityStatus.INSUFFICIENT_EVIDENCE,
    )


def score_manifest(
    session: Session,
    manifest_id: UUID,
    *,
    peers: list[dict[str, Any]] | None = None,
    store: ObjectStore | None = None,
) -> UUID:
    existing = session.scalar(
        select(MarketOpportunityScore.id).where(
            MarketOpportunityScore.manifest_id == manifest_id,
            MarketOpportunityScore.scoring_version == SCORING_VERSION,
        )
    )
    if existing:
        return existing
    row = session.get(AnalysisInputManifest, manifest_id)
    if row is None:
        raise LookupError("manifest_not_found")
    bundle = load_bundle(row, store)
    result = compute_score(bundle, peers or [bundle])
    session.execute(
        insert(MarketOpportunityScore)
        .values(
            id=uuid4(),
            manifest_id=manifest_id,
            scoring_version=SCORING_VERSION,
            status=result.status,
            score=result.score,
            coverage=result.coverage,
            components=[c.model_dump(mode="json") for c in result.components],
            data_origin=row.data_origin,
        )
        .on_conflict_do_nothing(index_elements=["manifest_id", "scoring_version"])
    )
    identity = session.scalar(
        select(MarketOpportunityScore.id).where(
            MarketOpportunityScore.manifest_id == manifest_id,
            MarketOpportunityScore.scoring_version == SCORING_VERSION,
        )
    )
    assert identity is not None
    return identity
