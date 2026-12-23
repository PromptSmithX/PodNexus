"""Deterministic match.v2 rules. Caller owns transactions; this module has no AI/network I/O."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from app.api.auth import Principal
from app.models import (
    AnalysisInputManifest,
    BlankRevision,
    MarketProduct,
    PrintTemplate,
    ProductAnalysis,
    SourcingRequest,
    Supplier,
    SupplierBlank,
    SupplierMatch,
)
from app.schemas.ai import MatchItem
from app.schemas.enums import (
    Availability,
    MatchReviewStatus,
    MatchStatus,
    SupplierApproval,
    TemplateStatus,
)
from app.schemas.intelligence import ProductAnalysisV1, ScoreComponentV1
from app.schemas.suppliers import MatchComparisonV1, MatchResultV1
from app.suppliers.connectors.mapping import classify_title
from app.suppliers.importer import revision_spec
from app.suppliers.registry import CatalogError, admin
from app.workflows.contracts import MatchOutcome

SYNONYMS = {
    "ornament": ("ornament", "decoration", "christmas_ornament"),
    "mug": ("mug", "coffee_mug"),
    "plaque": ("plaque",),
    "blanket": ("blanket",),
    "t_shirt": ("t_shirt", "tshirt"),
}
PRINT_TECH_ALIASES: dict[str, str] = {
    "uv_print": "uv_print",
    "uv_printing": "uv_print",
    "uv": "uv_print",
    "sublimation": "sublimation",
    "dye_sublimation": "sublimation",
    "dtg": "dtg",
    "dtf": "dtf",
    "laser_engraving": "laser_engraving",
    "engraving": "laser_engraving",
}


def _norm_print_tech(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    key = value.strip().lower().replace("-", "_").replace(" ", "_")
    return PRINT_TECH_ALIASES.get(key, key)


DEFAULT_WEIGHTS = {
    "physical_similarity": Decimal("0.35"),
    "printable_area": Decimal("0.20"),
    "material_technique": Decimal("0.20"),
    "cost_fulfillment": Decimal("0.10"),
    "evidence_completeness": Decimal("0.15"),
}


def known(value: Any) -> bool:
    return value is not None and value != "unknown" and value != ""


def evaluate(
    observed: dict[str, Any],
    market: str | None,
    revision: BlankRevision,
    owner: Supplier,
    templates: list[PrintTemplate],
    weights: dict[str, Decimal],
) -> MatchResultV1:
    spec = revision_spec(revision)
    reasons: list[str] = []
    changes: list[str] = []
    comparisons: list[MatchComparisonV1] = []
    evidence = observed.get("field_evidence", {})
    unknown = False
    incompatible = False

    def compare(
        field: str, left: Any, right: Any, *, critical: bool = True, adapt: bool = False
    ) -> None:
        nonlocal unknown, incompatible
        meta = evidence.get(field, {})
        verified = meta.get("observation") == "observed" and bool(meta.get("evidence_ids"))
        if not known(left) or not known(right):
            verdict, code = None, f"{field}_unknown"
            if critical:
                unknown = True
        elif left == right:
            verdict, code = True, None
        elif adapt:
            verdict, code = True, f"{field}_adaptation"
            changes.append(f"{field}: {left} -> {right}; rework artwork and verify supplier proof")
        else:
            verdict, code = False, f"{field}_incompatible"
            incompatible = True
        if critical and not verified:
            unknown = True
            reasons.append(f"{field}_unverified")
        if code:
            reasons.append(code)
        comparisons.append(
            MatchComparisonV1(
                field=field,
                market_value=left,
                supplier_value=right,
                compatible=verdict,
                reason_code=code,
                evidence_refs=[str(v) for v in meta.get("evidence_ids", [])],
            )
        )

    family = next(
        (key for key, values in SYNONYMS.items() if observed.get("product_type") in values),
        observed.get("product_type"),
    )
    compare("product_type", family, spec.product_type)
    # Ceramic and acrylic print alike on the same fixed outline; a die-cut item has no
    # ceramic equivalent, so it never takes the substitution.
    substitution = observed.get("shape") != "custom" and (
        observed.get("material"),
        spec.material,
    ) in {
        ("ceramic", "acrylic"),
        ("acrylic", "ceramic"),
    }
    compare("material", observed.get("material"), spec.material, adapt=substitution)
    if substitution:
        changes.append(
            "Review opacity/transparency, backing and color treatment for material substitution"
        )
    # A blank cut to the design can reproduce any fixed outline, so that pairing adapts.
    compare(
        "shape",
        observed.get("shape"),
        spec.shape,
        adapt=spec.shape == "custom" and observed.get("shape") != "custom",
    )
    size_keys = [
        key
        for key in ("diameter", "width", "height")
        if getattr(spec.dimensions_mm, key) is not None
    ]
    if not size_keys:
        unknown = True
        reasons.append("size_unknown")
    for key in size_keys:
        field = f"{key}_mm"
        left, right = observed.get(field), getattr(spec.dimensions_mm, key)
        meta = evidence.get(field, {})
        if (
            left is None
            and key in {"width", "height"}
            and spec.shape == "circle"
            and observed.get("shape") == "circle"
            and observed.get("diameter_mm") is not None
        ):
            left = observed.get("diameter_mm")
            meta = evidence.get("diameter_mm", {})
        tolerance = spec.tolerances.size_mm if spec.tolerances else None
        if (
            left is None
            or tolerance is None
            or meta.get("observation") != "observed"
            or not meta.get("evidence_ids")
        ):
            unknown = True
            reasons.append(f"{field}_unverified")
            verdict = None
        else:
            difference = abs(Decimal(str(left)) - Decimal(str(right)))
            verdict = difference <= tolerance
            if not verdict:
                changes.append(
                    f"Resize layout: {field} {left} -> {right} (supplier tolerance {tolerance} mm)"
                )
                reasons.append("size_adaptation")
        comparisons.append(
            MatchComparisonV1(
                field=field,
                market_value=str(left) if left is not None else None,
                supplier_value=str(right),
                compatible=verdict,
                reason_code="supplier_tolerance" if tolerance is not None else "tolerance_unknown",
                evidence_refs=[str(v) for v in meta.get("evidence_ids", [])],
            )
        )
    obs_tech = _norm_print_tech(observed.get("print_technology"))
    sup_tech = _norm_print_tech(spec.print.technology)
    tech_adapt = {obs_tech, sup_tech} == {"uv_print", "sublimation"}
    compare(
        "print_technology",
        obs_tech,
        sup_tech,
        adapt=tech_adapt,
    )
    sides = observed.get("print_sides")
    if sides is None or spec.print.sides is None:
        unknown = True
        reasons.append("print_sides_unknown")
    elif sides > spec.print.sides:
        incompatible = True
        reasons.append("print_sides_incompatible")
    if not market or market != spec.market:
        incompatible = bool(market)
        unknown = not bool(market) or unknown
        reasons.append("market_incompatible" if market else "market_unknown")
    if (
        owner.approval_status != SupplierApproval.APPROVED
        or spec.approval_status != SupplierApproval.APPROVED
    ):
        unknown = True
        reasons.append("approval_unverified")
    if spec.availability == Availability.UNAVAILABLE:
        incompatible = True
        reasons.append("unavailable")
    elif spec.availability == Availability.UNKNOWN:
        unknown = True
        reasons.append("availability_unknown")
    region_keys = {r.key for r in spec.print.regions}
    ready = (
        bool(region_keys)
        and region_keys == {t.region_key for t in templates}
        and all(
            t.status == TemplateStatus.VERIFIED and t.geometry and t.geometry.get("safe")
            for t in templates
            if isinstance(t.geometry, dict)
        )
        and all(isinstance(t.geometry, dict) for t in templates)
    )
    if not ready:
        unknown = True
        reasons.append("template_unverified")
    if owner.connector == "printify":
        if revision.geometry_status != "verified":
            unknown = True
            reasons.append("BLOCKED_GEOMETRY")
        if revision.url_kind != "product_detail":
            reasons.append("supplier_product_link_unverified")
        comparisons.append(
            MatchComparisonV1(
                field="supplier_catalog",
                market_value=None,
                supplier_value={
                    "geometry_status": revision.geometry_status,
                    "url_kind": revision.url_kind,
                    "product_url": revision.product_url,
                    "external_ids": revision.external_ids,
                },
                compatible=revision.geometry_status == "verified",
                reason_code=None if revision.geometry_status == "verified" else "BLOCKED_GEOMETRY",
                evidence_refs=spec.source_evidence_refs,
            )
        )
    if not spec.source_evidence_refs:
        unknown = True
        reasons.append("supplier_evidence_missing")
    status = (
        MatchStatus.INCOMPATIBLE
        if incompatible
        else MatchStatus.CANDIDATE_UNVERIFIED
        if unknown
        else MatchStatus.COMPATIBLE_WITH_CHANGES
        if changes
        else MatchStatus.EXACT_VERIFIED
    )
    compatible_comparisons = sum(c.compatible is True for c in comparisons)
    values = {
        "physical_similarity": Decimal(compatible_comparisons) / Decimal(max(len(comparisons), 1)),
        "printable_area": Decimal(int(ready)),
        "material_technique": Decimal(
            int(observed.get("material") == spec.material and known(spec.material))
        ),
        "cost_fulfillment": None
        if spec.unit_cost is None or spec.lead_time_days is None
        else Decimal(1) / (1 + spec.unit_cost + Decimal(spec.lead_time_days)),
        "evidence_completeness": Decimal(
            sum(bool(evidence.get(c.field, {}).get("evidence_ids")) for c in comparisons)
        )
        / Decimal(max(len(comparisons), 1)),
    }
    components = [
        ScoreComponentV1(
            name=name,
            weight=weight,
            value=values[name],
            raw={"required_changes": changes} if name == "physical_similarity" else {},
            evidence_ids=[],
            missing_reason="cost_or_lead_time_unknown" if values[name] is None else None,
        )
        for name, weight in weights.items()
    ]
    total = sum((c.weight * c.value for c in components if c.value is not None), Decimal(0))
    return MatchResultV1(
        status=status,
        score=total.quantize(Decimal("0.0001")),
        components=components,
        comparisons=comparisons,
        reason_codes=sorted(set(reasons)),
        required_changes=changes,
    )


def match_item(row: SupplierMatch) -> MatchItem:
    components = row.components if isinstance(row.components, list) else []
    changes: list[str] = next(
        (
            c.get("raw", {}).get("required_changes", [])
            for c in components
            if c.get("name") == "physical_similarity"
        ),
        [],
    )
    return MatchItem(
        id=row.id,
        manifest_id=row.manifest_id,
        analysis_id=row.analysis_id,
        blank_revision_id=row.blank_revision_id,
        matcher_version=row.matcher_version,
        result=MatchResultV1(
            status=row.status,
            score=row.score,
            components=components,
            comparisons=row.comparisons,
            reason_codes=row.reason_codes,
            required_changes=changes,
        ),
        review_status=row.review_status,
        data_origin=row.data_origin,
        created_at=row.created_at,
    )


class SupplierMatchingServiceImpl:
    matcher_version = "match.v2"

    def __init__(self, weights: dict[str, Decimal] | None = None) -> None:
        self.weights = weights or DEFAULT_WEIGHTS.copy()
        if (
            set(self.weights) != set(DEFAULT_WEIGHTS)
            or any(v < 0 for v in self.weights.values())
            or sum(self.weights.values()) != 1
        ):
            raise ValueError("matching weights must cover the five components and sum to one")

    def match(self, session: Session, manifest_id: UUID, analysis_id: UUID | None) -> MatchOutcome:
        manifest = session.scalar(
            select(AnalysisInputManifest)
            .where(AnalysisInputManifest.id == manifest_id)
            .with_for_update()
        )
        if manifest is None:
            raise CatalogError("manifest_not_found", 404)
        data = manifest.manifest if isinstance(manifest.manifest, dict) else {}
        raw_spec = data.get("physical_spec")
        observed = dict(raw_spec) if isinstance(raw_spec, dict) else {}
        raw_evidence = observed.get("field_evidence")
        observed["field_evidence"] = (
            {key: dict(value) for key, value in raw_evidence.items() if isinstance(value, dict)}
            if isinstance(raw_evidence, dict)
            else {}
        )
        if analysis_id is not None:
            analysis = session.get(ProductAnalysis, analysis_id)
            if (
                analysis is None
                or analysis.manifest_id != manifest.id
                or analysis.data_origin != manifest.data_origin
            ):
                raise CatalogError("analysis_manifest_mismatch")
            if analysis.status != "succeeded" or not isinstance(analysis.result, dict):
                raise CatalogError("analysis_not_succeeded")
            parsed = ProductAnalysisV1.model_validate(analysis.result)
            for hypothesis in parsed.physical_hypotheses:
                if not known(observed.get(hypothesis.field)):
                    observed[hypothesis.field] = hypothesis.value
                    observed["field_evidence"][hypothesis.field] = {
                        "observation": "inferred",
                        "evidence_ids": [str(i) for i in hypothesis.evidence_refs],
                    }
            profile = parsed.creative_features.personalization_profile
            # An item cut along its own art has no fixed outline: only blanks that are cut
            # to the uploaded design fit it, never a circle/heart/rectangle blank.
            if (
                profile is not None
                and profile.print_method == "shaped_cutout"
                and observed.get("shape_mode") in (None, "", "unknown", "custom")
            ):
                observed["shape"] = observed["shape_mode"] = "custom"
                observed["field_evidence"]["shape"] = {
                    "observation": "inferred",
                    "evidence_ids": [str(analysis.id)],
                }
        # Owner rule: the blank is the SAME product type as the source listing. The listing
        # title is the most reliable signal (e.g. "... Men Swim Trunks"); never fall back.
        product = session.get(MarketProduct, manifest.product_id)
        source_family = classify_title(product.title if product else None)
        if source_family:
            observed["product_type"] = source_family
        market_data = data.get("market_context")
        country = market_data.get("country") if isinstance(market_data, dict) else None
        # Sources are US storefronts (owner decision); only an explicit country narrows.
        market = country if isinstance(country, str) and country else "US"
        family = next(
            (key for key, values in SYNONYMS.items() if observed.get("product_type") in values),
            observed.get("product_type"),
        )
        query = (
            select(BlankRevision, Supplier)
            .join(SupplierBlank, SupplierBlank.current_revision_id == BlankRevision.id)
            .join(Supplier, Supplier.id == SupplierBlank.supplier_id)
            .where(
                BlankRevision.data_origin == manifest.data_origin,
                Supplier.data_origin == manifest.data_origin,
                Supplier.approval_status.in_(
                    [SupplierApproval.APPROVED, SupplierApproval.CANDIDATE]
                ),
            )
        )
        if known(family):
            query = query.where(
                BlankRevision.product_type.in_(SYNONYMS.get(str(family), (str(family),)))
            )
        if market:
            query = query.where(BlankRevision.market == market)
        candidates = session.execute(
            query.order_by(Supplier.code, SupplierBlank.sku, SupplierBlank.variant_key)
        ).all()
        matches = []
        for revision, owner in candidates:
            existing = session.scalar(
                select(SupplierMatch).where(
                    SupplierMatch.manifest_id == manifest_id,
                    SupplierMatch.blank_revision_id == revision.id,
                    SupplierMatch.matcher_version == self.matcher_version,
                )
            )
            if existing:
                matches.append(existing)
                continue
            templates = list(
                session.scalars(
                    select(PrintTemplate).where(PrintTemplate.blank_revision_id == revision.id)
                )
            )
            result = evaluate(observed, market, revision, owner, templates, self.weights)
            row = SupplierMatch(
                manifest_id=manifest_id,
                analysis_id=analysis_id,
                blank_revision_id=revision.id,
                matcher_version=self.matcher_version,
                status=result.status,
                score=result.score,
                components=[c.model_dump(mode="json") for c in result.components],
                comparisons=[c.model_dump(mode="json") for c in result.comparisons],
                reason_codes=result.reason_codes,
                review_status=MatchReviewStatus.PENDING,
                data_origin=manifest.data_origin,
            )
            session.add(row)
            session.flush()
            matches.append(row)
        rank = {
            MatchStatus.EXACT_VERIFIED: 0,
            MatchStatus.COMPATIBLE_WITH_CHANGES: 1,
            MatchStatus.CANDIDATE_UNVERIFIED: 2,
            MatchStatus.INCOMPATIBLE: 3,
        }
        matches.sort(
            key=lambda m: (rank[m.status], -(m.score or Decimal(0)), str(m.blank_revision_id))
        )
        eligible = [
            m
            for m in matches
            if m.status == MatchStatus.EXACT_VERIFIED
            or (
                m.status == MatchStatus.COMPATIBLE_WITH_CHANGES
                and m.review_status == MatchReviewStatus.ACCEPTED
            )
        ]
        sourcing = None
        if not eligible:
            sourcing = session.scalar(
                select(SourcingRequest).where(
                    SourcingRequest.manifest_id == manifest_id,
                    SourcingRequest.matcher_version == self.matcher_version,
                )
            )
            if sourcing is None:
                sourcing = SourcingRequest(
                    manifest_id=manifest_id,
                    matcher_version=self.matcher_version,
                    status="open",
                    reason_codes=["no_eligible_blank"],
                    data_origin=manifest.data_origin,
                )
                session.add(sourcing)
                session.flush()
        return MatchOutcome(
            match_ids=[m.id for m in matches],
            best_match_id=eligible[0].id if eligible else None,
            sourcing_request_id=sourcing.id if sourcing else None,
        )


def review_match(
    session: Session, match_id: UUID, status: MatchReviewStatus, actor: Principal, reason: str
) -> SupplierMatch:
    admin(actor)
    if status == MatchReviewStatus.PENDING or not reason.strip():
        raise CatalogError("review_decision_and_reason_required")
    row = session.scalar(
        select(SupplierMatch)
        .where(SupplierMatch.id == match_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise CatalogError("match_not_found", 404)
    if row.review_status != MatchReviewStatus.PENDING:
        raise CatalogError("match_already_reviewed", 409)
    if row.status == MatchStatus.INCOMPATIBLE and status == MatchReviewStatus.ACCEPTED:
        raise CatalogError("incompatible_match_cannot_be_accepted", 409)
    row.review_status, row.reviewed_by, row.review_reason = status, actor.identity, reason
    row.reviewed_at = datetime.now(UTC)
    session.flush()
    return row
