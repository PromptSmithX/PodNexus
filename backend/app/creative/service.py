import hashlib
import json
import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError, ReasoningProvider
from app.ai.budget import (
    compute_gemini_cost,
    estimate_gemini_cost,
    get_stage_budget,
    reconcile_reservation,
    reserve_budget,
    settle_failed_call,
)
from app.ai.providers.gemini import GeminiProvider
from app.ai.providers.mock import MockStructuredProvider
from app.core.settings import ai_live_ready, get_settings
from app.creative.brief import build_brief
from app.creative.context import CreativeContext, assemble
from app.creative.dedup import canonical_parts, comparison, fingerprint
from app.creative.errors import CreativeError
from app.creative.mock_fixtures import register_fixtures
from app.creative.prompts.creative_v1 import (
    PROMPT_VERSION,
    SYSTEM_INSTRUCTION,
    CreativeCandidatesV1,
    CreativeCandidateV1,
    fill,
)
from app.creative.validation import status, validate_spec
from app.models import (
    AIUsageEvent,
    ConceptFamily,
    IdeaReference,
    IdeaReview,
    IdeaRevision,
    ProductIdea,
    WorkflowEvent,
    WorkflowRun,
)
from app.schemas.ai import IdeaReviewCreate, IdeaRevisionCreate, StructuredRequest, StructuredResult
from app.schemas.creative import (
    DesignerBriefV1,
    ProductIdeaSpecV1,
    ValidationCheckV1,
    ValidationReportV1,
)
from app.schemas.enums import (
    CostStatus,
    DataOrigin,
    IdeaPipelineStatus,
    IdeaReviewDecision,
    IdeaReviewStatus,
    ProviderProfile,
    StageName,
)


def spec_hash(spec: ProductIdeaSpecV1) -> str:
    return hashlib.sha256(
        json.dumps(spec.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()


def revision_status(report: ValidationReportV1) -> str:
    result = status(report)
    return (
        "failed"
        if result == IdeaPipelineStatus.VALIDATION_FAILED
        else "passed"
        if result == IdeaPipelineStatus.REVIEW_READY
        else "needs_review"
    )


def lock_origin(session: Session, context: CreativeContext) -> None:
    # Serialize same-origin fingerprint comparisons across processes; DB uniqueness is final defense.
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
        {"key": "creative:" + context.data_origin.value},
    )


class CreativeServiceImpl:
    def __init__(self, *, near_threshold: float = 0.6, min_type_pt: float = 8) -> None:
        if not 0 <= near_threshold <= 1 or min_type_pt <= 0:
            raise ValueError("invalid creative configuration")
        self.near_threshold = near_threshold
        self.min_type_pt = min_type_pt

    def _outcome(
        self,
        session: Session,
        context: CreativeContext,
        run_id: UUID | None,
        reason: str,
        result: StructuredResult | None = None,
        *,
        cost_usd: Decimal | None = None,
        cost_status: CostStatus | None = None,
    ) -> None:
        resolved_cost = (
            cost_usd
            if cost_usd is not None
            else (Decimal(0) if result and result.provider == "mock" else None)
        )
        resolved_status = (
            cost_status
            if cost_status is not None
            else (CostStatus.ACTUAL if result and result.provider == "mock" else CostStatus.UNKNOWN)
        )
        session.add(
            AIUsageEvent(
                operation="creative." + reason,
                provider=result.provider if result else "validation",
                model=result.model if result else None,
                workflow_run_id=run_id,
                entity_id=context.manifest_id,
                input_tokens=result.usage.input_tokens if result else None,
                output_tokens=result.usage.output_tokens if result else None,
                images=None,
                cost_usd=resolved_cost,
                cost_status=resolved_status,
                data_origin=context.data_origin,
            )
        )
        if run_id:
            if reason.startswith("candidate_dropped."):
                from app.workflows.stages.context import increment_counters

                increment_counters(session, run_id, validation_failed=1)
            session.add(
                WorkflowEvent(
                    run_id=run_id,
                    stage=StageName.PROPOSE,
                    event_type=reason,
                    entity_id=context.manifest_id,
                    reason_code=reason,
                    provider=result.provider if result else None,
                    model=result.model if result else None,
                    usage=result.usage.model_dump() if result else None,
                )
            )

    async def propose(
        self,
        sessions: Callable[[], Session],
        manifest_id: UUID,
        match_id: UUID,
        reasoning: ReasoningProvider,
        *,
        max_ideas: int,
        run_id: UUID | None,
    ) -> list[UUID]:
        if not 1 <= max_ideas <= 10:
            raise CreativeError("max_ideas_out_of_bounds", 422)
        with sessions() as session:
            context = assemble(session, manifest_id, match_id)
            if run_id:
                run = session.get(WorkflowRun, run_id)
                if run is None or run.data_origin != context.data_origin:
                    raise CreativeError("run_origin_mismatch")
            existing = list(
                session.scalars(
                    select(IdeaRevision.id)
                    .join(IdeaReference, IdeaReference.idea_revision_id == IdeaRevision.id)
                    .where(
                        IdeaReference.manifest_id == manifest_id,
                        IdeaReference.analysis_id == context.analysis_id,
                        IdeaReference.match_id == match_id,
                        IdeaRevision.prompt_version == PROMPT_VERSION,
                    )
                    .order_by(IdeaRevision.created_at, IdeaRevision.id)
                    .limit(max_ideas)
                )
            )
            if existing:
                return existing
        if isinstance(reasoning, MockStructuredProvider):
            register_fixtures(reasoning, context)
        schema = CreativeCandidatesV1.model_json_schema()
        schema["properties"]["candidates"]["maxItems"] = max_ideas
        request = StructuredRequest(
            system_instruction=SYSTEM_INSTRUCTION,
            untrusted_data_blocks=[context.model_dump_json(), json.dumps({"max_ideas": max_ideas})],
            response_json_schema=schema,
            max_output_tokens=12000,
        )

        profile = (
            ProviderProfile.CONFIGURED
            if isinstance(reasoning, GeminiProvider)
            else ProviderProfile.MOCK
        )
        call_count = 0

        async def call(req: StructuredRequest) -> StructuredResult | None:
            nonlocal call_count
            settings = get_settings()
            if profile == ProviderProfile.CONFIGURED:
                ready, reasons = ai_live_ready(settings)
                if not ready or context.data_origin == DataOrigin.FIXTURE:
                    raise AIProviderError(
                        "disabled", diagnostics=reasons or ["fixture_configured_forbidden"]
                    )
            stage_ctx = get_stage_budget()
            use_stage_reservation = stage_ctx is not None and call_count == 0
            call_count += 1
            with sessions() as s, s.begin():
                if use_stage_reservation:
                    assert stage_ctx is not None
                    reservation_id = stage_ctx.reservation_id
                else:
                    est = estimate_gemini_cost(settings, profile)
                    reservation = reserve_budget(
                        s,
                        settings=settings,
                        profile=profile,
                        amount_usd=est,
                        workflow_run_id=run_id
                        or (stage_ctx.workflow_run_id if stage_ctx else None),
                    )
                    reservation_id = reservation.id
            try:
                result = await reasoning.generate(req)
            except AIProviderError as exc:
                with sessions() as s, s.begin():
                    settle_failed_call(s, reservation_id, exc, profile=profile)
                    self._outcome(s, context, run_id, "provider_" + exc.code)
                if exc.code == "invalid_output":
                    return None
                raise
            except Exception as exc:
                with sessions() as s, s.begin():
                    settle_failed_call(s, reservation_id, exc, profile=profile)
                raise
            cost_usd, cost_status = compute_gemini_cost(settings, result.usage, profile)
            with sessions() as s, s.begin():
                reconcile_reservation(s, reservation_id, actual_usd=cost_usd)
                self._outcome(
                    s,
                    context,
                    run_id,
                    "propose",
                    result,
                    cost_usd=cost_usd,
                    cost_status=cost_status,
                )
            return result

        result = await call(request)
        raw = result.parsed_json.get("candidates") if result else None
        envelope_repaired = False
        if not isinstance(raw, list) or len(raw) > max_ideas:
            envelope_repaired = True
            result = await call(
                request.model_copy(
                    update={
                        "system_instruction": SYSTEM_INSTRUCTION
                        + "\nRepair invalid output: return a bounded candidates list."
                    }
                )
            )
            raw = result.parsed_json.get("candidates") if result else None
        if not isinstance(raw, list) or len(raw) > max_ideas:
            with sessions() as s, s.begin():
                self._outcome(s, context, run_id, "candidate_dropped.invalid_envelope")
            return []
        ids: list[UUID] = []
        for candidate_raw in raw:
            candidate: CreativeCandidateV1 | None = None
            report: ValidationReportV1 | None = None
            for attempt in range(1 if envelope_repaired else 2):
                try:
                    candidate = CreativeCandidateV1.model_validate(candidate_raw)
                    spec = fill(candidate, context=context)
                    report = validate_spec(spec, context, min_type_pt=self.min_type_pt)
                    if status(report) != IdeaPipelineStatus.VALIDATION_FAILED:
                        break
                except ValidationError:
                    candidate = None
                if attempt == 0 and not envelope_repaired:
                    repair = await call(
                        request.model_copy(
                            update={
                                "system_instruction": SYSTEM_INSTRUCTION
                                + "\nRepair this single invalid candidate; return one candidate. Correct schema, geometry and personalization errors.",
                                "untrusted_data_blocks": [
                                    context.model_dump_json(),
                                    json.dumps(candidate_raw),
                                    report.model_dump_json() if report else "schema_invalid",
                                ],
                            }
                        )
                    )
                    repaired = repair.parsed_json.get("candidates") if repair else None
                    candidate_raw = (
                        repaired[0] if isinstance(repaired, list) and len(repaired) == 1 else None
                    )
            if (
                candidate is None
                or report is None
                or status(report) == IdeaPipelineStatus.VALIDATION_FAILED
            ):
                with sessions() as s, s.begin():
                    self._outcome(s, context, run_id, "candidate_dropped.validation_failed")
                continue
            spec = fill(candidate, context=context)
            if run_id and self._duplicate_in_run(sessions, run_id, spec):
                with sessions() as s, s.begin():
                    self._outcome(s, context, run_id, "candidate_dropped.duplicate_in_run")
                continue
            with sessions() as s, s.begin():
                # Recheck eligibility/provenance after external work; never trust stale approval.
                fresh = assemble(s, manifest_id, match_id)
                if (
                    fresh.blank_revision_id != context.blank_revision_id
                    or fresh.analysis_id != context.analysis_id
                ):
                    raise CreativeError("creative_input_changed")
                lock_origin(s, context)
                revision_id = self._persist(s, context, spec, report, result, run_id)
                ids.append(revision_id)
        return list(dict.fromkeys(ids))

    @staticmethod
    def _duplicate_in_run(
        sessions: Callable[[], Session], run_id: UUID, spec: ProductIdeaSpecV1
    ) -> bool:
        """Near-identical ideas in one run waste Muse work: token Jaccard >= 0.6 is a repeat."""

        def tokens(value: ProductIdeaSpecV1 | dict[str, Any]) -> set[str]:
            data = value.model_dump() if isinstance(value, ProductIdeaSpecV1) else value
            text = f"{data.get('title_en', '')} {(data.get('concept') or {}).get('story', '')}"
            return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) > 2}

        mine = tokens(spec)
        if not mine:
            return False
        with sessions() as s:
            specs: list[Any] = list(
                s.scalars(
                    select(IdeaRevision.spec)
                    .join(ProductIdea, ProductIdea.current_revision_id == IdeaRevision.id)
                    .where(ProductIdea.workflow_run_id == run_id)
                )
            )
            for other in specs:
                theirs = tokens(other) if isinstance(other, dict) else set()
                if theirs and len(mine & theirs) / len(mine | theirs) >= 0.6:
                    return True
        return False

    def _persist(
        self,
        session: Session,
        context: CreativeContext,
        spec: ProductIdeaSpecV1,
        report: ValidationReportV1,
        result: StructuredResult | None,
        run_id: UUID | None,
    ) -> UUID:
        fp = fingerprint(spec, context.blank.product_type or "unknown")
        exact = session.scalar(
            select(ProductIdea).where(
                ProductIdea.data_origin == context.data_origin, ProductIdea.fingerprint == fp
            )
        )
        if exact and exact.current_revision_id:
            self._outcome(session, context, run_id, "duplicate_rejected")
            return exact.current_revision_id
        family_id: UUID | None = None
        breakdown: dict[str, Any] = {
            "fingerprint": fp,
            "canonical": canonical_parts(spec, context.blank.product_type or "unknown"),
        }
        rows = session.execute(
            select(ProductIdea, IdeaRevision)
            .join(IdeaRevision, ProductIdea.current_revision_id == IdeaRevision.id)
            .join(ConceptFamily, ProductIdea.concept_family_id == ConceptFamily.id)
            .where(
                ProductIdea.data_origin == context.data_origin,
                ConceptFamily.product_type == (context.blank.product_type or "unknown"),
            )
            .order_by(ProductIdea.created_at, ProductIdea.id)
        ).all()
        for prior, revision in rows:
            comp = comparison(spec, ProductIdeaSpecV1.model_validate(revision.spec))
            if float(str(comp["jaccard"])) >= self.near_threshold:
                family_id = prior.concept_family_id
                breakdown.update({"near_idea_id": str(prior.id), "comparison": comp})
                report.checks.append(
                    ValidationCheckV1(
                        code="near_duplicate",
                        passed=False,
                        severity="warning",
                        path="concept",
                        message=json.dumps(breakdown, sort_keys=True),
                    )
                )
                break
        report.checks.append(
            ValidationCheckV1(
                code="dedup_comparison",
                passed=True,
                severity="warning",
                path="concept",
                message=json.dumps(breakdown, sort_keys=True),
            )
        )
        if family_id is None:
            family = ConceptFamily(
                id=uuid4(),
                product_type=context.blank.product_type or "unknown",
                fingerprint=fp,
                label=spec.title_en,
                data_origin=context.data_origin,
            )
            session.add(family)
            session.flush()
            family_id = family.id
        idea = ProductIdea(
            id=uuid4(),
            concept_family_id=family_id,
            fingerprint=fp,
            pipeline_status=status(report),
            review_status=IdeaReviewStatus.PENDING,
            data_origin=context.data_origin,
            workflow_run_id=run_id,
            score=None,
        )
        session.add(idea)
        session.flush()
        revision = IdeaRevision(
            id=uuid4(),
            idea_id=idea.id,
            revision=1,
            spec=spec.model_dump(mode="json"),
            spec_hash=spec_hash(spec),
            blank_revision_id=context.blank_revision_id,
            validation_status=revision_status(report),
            validation=report.model_dump(mode="json"),
            provider=result.provider if result else "unknown",
            model=result.model if result else None,
            prompt_version=PROMPT_VERSION,
            created_by="creative_service",
        )
        session.add(revision)
        session.flush()
        session.add(
            IdeaReference(
                idea_revision_id=revision.id,
                manifest_id=context.manifest_id,
                analysis_id=context.analysis_id,
                match_id=context.match_id,
                evidence_ids=[str(e) for e in context.evidence_refs],
            )
        )
        idea.current_revision_id = revision.id
        session.flush()
        return revision.id

    def validate(self, session: Session, idea_revision_id: UUID) -> ValidationReportV1:
        revision = session.get(IdeaRevision, idea_revision_id)
        if revision is None:
            raise CreativeError("revision_missing", 404)
        ref = session.scalar(
            select(IdeaReference).where(IdeaReference.idea_revision_id == revision.id)
        )
        if ref is None or ref.match_id is None:
            raise CreativeError("revision_reference_missing")
        context = assemble(session, ref.manifest_id, ref.match_id)
        report = validate_spec(revision.spec, context, min_type_pt=self.min_type_pt)
        # Preserve comparison audit when deterministically revalidating a pinned revision.
        old = ValidationReportV1.model_validate(revision.validation)
        report.checks.extend(
            c for c in old.checks if c.code in {"dedup_comparison", "near_duplicate"}
        )
        return report

    def revise(
        self,
        session: Session,
        idea_id: UUID,
        body: IdeaRevisionCreate,
        *,
        actor: str,
        revision_id: UUID | None = None,
    ) -> IdeaRevision:
        idea = session.scalar(
            select(ProductIdea).where(ProductIdea.id == idea_id).with_for_update()
        )
        if idea is None:
            raise CreativeError("idea_missing", 404)
        if idea.current_revision_id != body.parent_revision_id:
            # Exact edit replay is safe; a different child is stale.
            prior = session.scalar(
                select(IdeaRevision).where(
                    IdeaRevision.idea_id == idea_id,
                    IdeaRevision.spec_hash == spec_hash(body.spec),
                    IdeaRevision.parent_revision_id == body.parent_revision_id,
                )
            )
            if prior:
                return prior
            raise CreativeError("stale_revision")
        parent = session.get(IdeaRevision, body.parent_revision_id)
        assert parent is not None
        ref = session.scalar(
            select(IdeaReference).where(IdeaReference.idea_revision_id == parent.id)
        )
        if ref is None or ref.match_id is None:
            raise CreativeError("revision_reference_missing")
        context = assemble(session, ref.manifest_id, ref.match_id)
        if (
            body.spec.blank_revision_id != parent.blank_revision_id
            or body.spec.market_reference_ids != [ref.manifest_id]
            or not set(body.spec.evidence_refs) <= set(context.evidence_refs)
        ):
            raise CreativeError("revision_pinned_reference_change", 422)
        if spec_hash(body.spec) == parent.spec_hash:
            return parent
        report = validate_spec(body.spec, context, min_type_pt=self.min_type_pt)
        revision = IdeaRevision(
            id=revision_id or uuid4(),
            idea_id=idea_id,
            revision=parent.revision + 1,
            parent_revision_id=parent.id,
            spec=body.spec.model_dump(mode="json"),
            spec_hash=spec_hash(body.spec),
            blank_revision_id=parent.blank_revision_id,
            validation_status=revision_status(report),
            validation=report.model_dump(mode="json"),
            provider="human",
            model=None,
            prompt_version=PROMPT_VERSION,
            created_by=actor,
        )
        session.add(revision)
        session.flush()
        session.add(
            IdeaReference(
                idea_revision_id=revision.id,
                manifest_id=ref.manifest_id,
                analysis_id=ref.analysis_id,
                match_id=ref.match_id,
                evidence_ids=[str(e) for e in body.spec.evidence_refs],
            )
        )
        idea.current_revision_id = revision.id
        idea.pipeline_status = status(report)
        idea.review_status = IdeaReviewStatus.PENDING
        session.flush()
        return revision

    def review(
        self,
        session: Session,
        idea_id: UUID,
        body: IdeaReviewCreate,
        *,
        actor: str,
        review_id: UUID | None = None,
    ) -> IdeaReview:
        idea = session.scalar(
            select(ProductIdea).where(ProductIdea.id == idea_id).with_for_update()
        )
        if idea is None:
            raise CreativeError("idea_missing", 404)
        if (
            idea.current_revision_id != (body.expected_revision_id or body.idea_revision_id)
            or body.idea_revision_id != idea.current_revision_id
        ):
            raise CreativeError("stale_revision")
        if body.decision == IdeaReviewDecision.REJECTED and not (body.reason_code or "").strip():
            raise CreativeError("rejection_reason_required", 422)
        if body.decision == IdeaReviewDecision.APPROVED:
            if idea.pipeline_status != IdeaPipelineStatus.REVIEW_READY:
                raise CreativeError("idea_not_review_ready")
            if (
                status(self.validate(session, body.idea_revision_id))
                != IdeaPipelineStatus.REVIEW_READY
            ):
                raise CreativeError("idea_not_review_ready")
        review = IdeaReview(
            id=review_id or uuid4(),
            idea_id=idea_id,
            idea_revision_id=body.idea_revision_id,
            actor=actor,
            decision=body.decision,
            reason_code=body.reason_code,
            reason_text=body.reason_text,
        )
        session.add(review)
        idea.review_status = IdeaReviewStatus(body.decision.value)
        session.flush()
        return review

    def brief(self, session: Session, idea_id: UUID) -> DesignerBriefV1:
        return build_brief(session, idea_id)
