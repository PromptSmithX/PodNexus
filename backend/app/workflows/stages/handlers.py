"""Durable stage handlers for the Phase 2 development workflow."""

import json
from collections.abc import Awaitable, Callable
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError
from app.ai.budget import (
    StageBudgetContext,
    compute_gemini_cost,
    estimate_gemini_cost,
    mark_reservation_uncertain,
    reconcile_reservation,
    release_reservation,
    reserve_budget,
    reset_stage_budget,
    set_stage_budget,
)
from app.ai.json_repair import validate_structured
from app.ai.usage import record_usage_event
from app.models import (
    AIBudgetReservation,
    IdeaRevision,
    IdeaVisual,
    ImageGeneration,
    ProductAnalysis,
    ProductIdea,
    WorkflowRun,
    WorkflowStageJob,
)
from app.schemas.ai import ProviderImage, VisionRequest
from app.schemas.creative import ProductIdeaSpecV1
from app.schemas.enums import (
    AnalysisStatus,
    CostStatus,
    IdeaPipelineStatus,
    ReservationStatus,
    StageName,
    VisualRole,
    WorkflowStatus,
)
from app.schemas.workflow import DevelopmentRunCreate
from app.workflows.contracts import CandidateQuery
from app.workflows.queue import enqueue_stage_job, record_event
from app.workflows.stages.context import StageContext, StageResult, increment_counters
from app.workflows.visuals import VisualQARubricV1

QA_PROMPT_VERSION = "visual_qa.v1"


def _is_canceled(session: Session, run_id: UUID) -> bool:
    run = session.get(WorkflowRun, run_id, populate_existing=True)
    return (
        run is None or run.status == WorkflowStatus.CANCELED or run.cancel_requested_at is not None
    )


async def handle_select_candidates(
    ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob
) -> StageResult:
    params = DevelopmentRunCreate.model_validate(run.params)
    with ctx.sessions() as session, session.begin():
        if _is_canceled(session, run.id):
            return StageResult(output_refs={}, reason_code="canceled")
        query = CandidateQuery(
            data_origin=run.data_origin,
            market_source_ids=params.market_source_ids,
            market=params.market,
            max_candidates=params.max_candidates,
            snapshot_cutoff=params.snapshot_cutoff,
        )
        manifest_ids = ctx.registry.intelligence.select_candidates(session, query)
        increment_counters(session, run.id, eligible=len(manifest_ids))
        for manifest_id in manifest_ids:
            enqueue_stage_job(
                session,
                run,
                StageName.ENRICH,
                entity_type="manifest",
                entity_id=manifest_id,
                input_refs={"manifest_id": str(manifest_id)},
                max_attempts=ctx.settings.ai_max_attempts,
                now=ctx.clock(),
            )
    if not manifest_ids:
        return StageResult(
            output_refs={"manifest_ids": []},
            blocked_reason="no_eligible_candidates",
            reason_code="no_eligible_candidates",
        )
    return StageResult(output_refs={"manifest_ids": [str(m) for m in manifest_ids]})


async def handle_enrich(ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob) -> StageResult:
    assert job.entity_id is not None
    manifest_id = job.entity_id

    with ctx.sessions() as session, session.begin():
        if _is_canceled(session, run.id):
            return StageResult(output_refs={}, reason_code="canceled")
        est = estimate_gemini_cost(ctx.settings, run.provider_profile)
        reservation = reserve_budget(
            session,
            settings=ctx.settings,
            profile=run.provider_profile,
            amount_usd=est,
            workflow_run_id=run.id,
            stage_job_id=job.id,
            run_budget_usd=run.budget_usd,
            now=ctx.clock(),
        )
        reservation_id = reservation.id

    token = set_stage_budget(StageBudgetContext(run.id, job.id, reservation_id))
    try:
        analysis_id = await ctx.registry.intelligence.analyze(
            ctx.sessions, manifest_id, ctx.providers.vision
        )
    except AIProviderError as exc:
        with ctx.sessions() as session, session.begin():
            res_row = session.get(AIBudgetReservation, reservation_id)
            if res_row is not None and res_row.status == ReservationStatus.RESERVED:
                if "submit_ambiguous" in exc.diagnostics:
                    mark_reservation_uncertain(session, reservation_id, now=ctx.clock())
                else:
                    release_reservation(session, reservation_id, now=ctx.clock())
        raise
    except Exception:
        with ctx.sessions() as session, session.begin():
            res_row = session.get(AIBudgetReservation, reservation_id)
            if res_row is not None and res_row.status == ReservationStatus.RESERVED:
                release_reservation(session, reservation_id, now=ctx.clock())
        raise
    finally:
        reset_stage_budget(token)

    with ctx.sessions() as session, session.begin():
        res_row = session.get(AIBudgetReservation, reservation_id)
        if res_row is not None and res_row.status == ReservationStatus.RESERVED:
            reconcile_reservation(
                session,
                reservation_id,
                actual_usd=Decimal(0) if run.provider_profile == "mock" else None,
                now=ctx.clock(),
            )
        analysis = session.get(ProductAnalysis, analysis_id)
        if analysis is not None and analysis.status != AnalysisStatus.SUCCEEDED:
            code = analysis.error.get("code") if isinstance(analysis.error, dict) else None
            raise AIProviderError(
                "budget_exceeded"
                if code == "budget_exceeded"
                else "disabled"
                if code == "disabled"
                else "invalid_output",
                diagnostics=["analysis_not_succeeded"],
            )
        record_usage_event(
            session,
            operation="vision_enrich",
            provider="mock" if run.provider_profile == "mock" else ctx.settings.ai_vision_provider,
            model=None if run.provider_profile == "mock" else ctx.settings.ai_vision_model,
            data_origin=run.data_origin,
            cost_status=CostStatus.ACTUAL if run.provider_profile == "mock" else CostStatus.UNKNOWN,
            cost_usd=Decimal(0) if run.provider_profile == "mock" else None,
            workflow_run_id=run.id,
            stage_job_id=job.id,
            entity_id=manifest_id,
        )
        increment_counters(session, run.id, analyzed=1)
        if not _is_canceled(session, run.id):
            enqueue_stage_job(
                session,
                run,
                StageName.MATCH_BLANK,
                entity_type="manifest",
                entity_id=manifest_id,
                input_refs={"manifest_id": str(manifest_id), "analysis_id": str(analysis_id)},
                max_attempts=ctx.settings.ai_max_attempts,
                now=ctx.clock(),
            )
    return StageResult(output_refs={"analysis_id": str(analysis_id)})


async def handle_match_blank(
    ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob
) -> StageResult:
    assert job.entity_id is not None
    manifest_id = job.entity_id
    raw_analysis_id = (
        job.input_refs.get("analysis_id") if isinstance(job.input_refs, dict) else None
    )
    analysis_id = UUID(raw_analysis_id) if isinstance(raw_analysis_id, str) else None

    with ctx.sessions() as session, session.begin():
        if _is_canceled(session, run.id):
            return StageResult(output_refs={}, reason_code="canceled")
        outcome = ctx.registry.suppliers.match(session, manifest_id, analysis_id)
        if outcome.best_match_id is None:
            increment_counters(session, run.id, sourcing_required=1)
            return StageResult(
                output_refs={
                    "match_ids": [str(m) for m in outcome.match_ids],
                    "best_match_id": None,
                    "sourcing_request_id": (
                        str(outcome.sourcing_request_id) if outcome.sourcing_request_id else None
                    ),
                },
                reason_code="sourcing_required",
            )
        increment_counters(session, run.id, matched=1)
        enqueue_stage_job(
            session,
            run,
            StageName.PROPOSE,
            entity_type="match",
            entity_id=outcome.best_match_id,
            input_refs={
                "manifest_id": str(manifest_id),
                "analysis_id": str(analysis_id) if analysis_id else None,
                "match_id": str(outcome.best_match_id),
            },
            max_attempts=ctx.settings.ai_max_attempts,
            now=ctx.clock(),
        )
    return StageResult(
        output_refs={
            "match_ids": [str(m) for m in outcome.match_ids],
            "best_match_id": str(outcome.best_match_id),
        }
    )


async def handle_propose(ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob) -> StageResult:
    assert job.entity_id is not None
    match_id = job.entity_id
    assert isinstance(job.input_refs, dict)
    manifest_id = UUID(str(job.input_refs["manifest_id"]))
    params = DevelopmentRunCreate.model_validate(run.params)
    max_ideas = min(3, params.target_ideas)

    with ctx.sessions() as session, session.begin():
        if _is_canceled(session, run.id):
            return StageResult(output_refs={}, reason_code="canceled")
        est = estimate_gemini_cost(ctx.settings, run.provider_profile)
        reservation = reserve_budget(
            session,
            settings=ctx.settings,
            profile=run.provider_profile,
            amount_usd=est,
            workflow_run_id=run.id,
            stage_job_id=job.id,
            run_budget_usd=run.budget_usd,
            now=ctx.clock(),
        )
        reservation_id = reservation.id

    token = set_stage_budget(StageBudgetContext(run.id, job.id, reservation_id))
    try:
        revision_ids = await ctx.registry.creative.propose(
            ctx.sessions,
            manifest_id,
            match_id,
            ctx.providers.reasoning,
            max_ideas=max_ideas,
            run_id=run.id,
        )
    except AIProviderError as exc:
        with ctx.sessions() as session, session.begin():
            res_row = session.get(AIBudgetReservation, reservation_id)
            if res_row is not None and res_row.status == ReservationStatus.RESERVED:
                if "submit_ambiguous" in exc.diagnostics:
                    mark_reservation_uncertain(session, reservation_id, now=ctx.clock())
                else:
                    release_reservation(session, reservation_id, now=ctx.clock())
        raise
    except Exception:
        with ctx.sessions() as session, session.begin():
            res_row = session.get(AIBudgetReservation, reservation_id)
            if res_row is not None and res_row.status == ReservationStatus.RESERVED:
                release_reservation(session, reservation_id, now=ctx.clock())
        raise
    finally:
        reset_stage_budget(token)

    with ctx.sessions() as session, session.begin():
        res_row = session.get(AIBudgetReservation, reservation_id)
        if res_row is not None and res_row.status == ReservationStatus.RESERVED:
            reconcile_reservation(
                session,
                reservation_id,
                actual_usd=Decimal(0) if run.provider_profile == "mock" else None,
                now=ctx.clock(),
            )
        record_usage_event(
            session,
            operation="creative_propose",
            provider=(
                "mock" if run.provider_profile == "mock" else ctx.settings.ai_reasoning_provider
            ),
            model=None if run.provider_profile == "mock" else ctx.settings.ai_reasoning_model,
            data_origin=run.data_origin,
            cost_status=CostStatus.ACTUAL if run.provider_profile == "mock" else CostStatus.UNKNOWN,
            cost_usd=Decimal(0) if run.provider_profile == "mock" else None,
            workflow_run_id=run.id,
            stage_job_id=job.id,
            entity_id=match_id,
        )
        increment_counters(session, run.id, ideas_proposed=len(revision_ids))
        if not _is_canceled(session, run.id):
            for rev_id in revision_ids:
                enqueue_stage_job(
                    session,
                    run,
                    StageName.VALIDATE,
                    entity_type="idea_revision",
                    entity_id=rev_id,
                    input_refs={"idea_revision_id": str(rev_id)},
                    max_attempts=ctx.settings.ai_max_attempts,
                    now=ctx.clock(),
                )
    return StageResult(output_refs={"idea_revision_ids": [str(r) for r in revision_ids]})


async def handle_validate(
    ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob
) -> StageResult:
    assert job.entity_id is not None
    idea_revision_id = job.entity_id

    with ctx.sessions() as session, session.begin():
        if _is_canceled(session, run.id):
            return StageResult(output_refs={}, reason_code="canceled")
        report = ctx.registry.creative.validate(session, idea_revision_id)
        passed = all(c.passed for c in report.checks if c.severity == "error")
        if not passed:
            increment_counters(session, run.id, validation_failed=1)
            revision = session.get(IdeaRevision, idea_revision_id)
            if revision is not None:
                idea = session.get(ProductIdea, revision.idea_id)
                if idea is not None:
                    idea.pipeline_status = IdeaPipelineStatus.VALIDATION_FAILED
                    idea.updated_at = ctx.clock()
            return StageResult(
                output_refs={"passed": False},
                reason_code="validation_failed",
            )
        enqueue_stage_job(
            session,
            run,
            StageName.GENERATE_VISUAL,
            entity_type="idea_revision",
            entity_id=idea_revision_id,
            input_refs={"idea_revision_id": str(idea_revision_id)},
            max_attempts=ctx.settings.ai_max_attempts,
            now=ctx.clock(),
        )
    return StageResult(output_refs={"passed": True})


def _linked_generations(
    session: Session, idea_revision_id: UUID
) -> list[tuple[IdeaVisual, ImageGeneration]]:
    return list(
        session.execute(
            select(IdeaVisual, ImageGeneration)
            .join(ImageGeneration, ImageGeneration.id == IdeaVisual.image_generation_id)
            .where(IdeaVisual.idea_revision_id == idea_revision_id)
            .order_by(IdeaVisual.created_at, IdeaVisual.id)
        ).all()
    )


async def handle_generate_visual(
    ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob
) -> StageResult:
    assert job.entity_id is not None
    idea_revision_id = job.entity_id
    params = DevelopmentRunCreate.model_validate(run.params)

    with ctx.sessions() as session, session.begin():
        if _is_canceled(session, run.id):
            return StageResult(output_refs={}, reason_code="canceled")
        if params.max_images == 0 or ctx.settings.ai_max_images_per_idea == 0:
            enqueue_stage_job(
                session,
                run,
                StageName.PUBLISH_TO_REVIEW_FEED,
                entity_type="idea_revision",
                entity_id=idea_revision_id,
                input_refs={"idea_revision_id": str(idea_revision_id)},
                max_attempts=ctx.settings.ai_max_attempts,
                now=ctx.clock(),
            )
            return StageResult(output_refs={"generation_ids": []}, reason_code="max_images_zero")

        revision = session.get(IdeaRevision, idea_revision_id)
        assert revision is not None
        spec = ProductIdeaSpecV1.model_validate(revision.spec)
        requested_roles = [r.role for r in spec.visual_requests] or [
            VisualRole.CONCEPT_ARTWORK,
            VisualRole.PRODUCT_MOCKUP,
        ]
        # Respect per-idea limit while keeping artwork before mockup.
        requested_roles = requested_roles[: ctx.settings.ai_max_images_per_idea]

        linked = _linked_generations(session, idea_revision_id)
        by_role = {vis.role: (vis, gen) for vis, gen in linked}

        # Step 1: Ensure concept_artwork is requested first (mockup waits for artwork output).
        if (
            VisualRole.CONCEPT_ARTWORK in requested_roles
            and VisualRole.CONCEPT_ARTWORK not in by_role
        ):
            ctx.registry.visuals.request_visuals(
                session,
                idea_revision_id,
                roles=[VisualRole.CONCEPT_ARTWORK],
                run_id=run.id,
            )
            return StageResult(output_refs={}, deferred=True, defer_seconds=0.5)

        # Check current status of all existing generations.
        for _, gen in linked:
            if gen.status == "ambiguous":
                return StageResult(
                    output_refs={"ambiguous_generation_id": str(gen.id)},
                    ambiguous=True,
                    reason_code="submit_ambiguous",
                )
            if gen.status in {"queued", "submitting", "running"}:
                return StageResult(output_refs={}, deferred=True, defer_seconds=0.5)

        # Step 2: Now that concept_artwork (if any) is terminal, request product_mockup if needed.
        if (
            VisualRole.PRODUCT_MOCKUP in requested_roles
            and VisualRole.PRODUCT_MOCKUP not in by_role
        ):
            created = ctx.registry.visuals.request_visuals(
                session,
                idea_revision_id,
                roles=[VisualRole.PRODUCT_MOCKUP],
                run_id=run.id,
            )
            if created:
                return StageResult(output_refs={}, deferred=True, defer_seconds=0.5)

        # All requested generations are terminal.
        succeeded_gens = [gen for _, gen in linked if gen.status == "succeeded"]
        if succeeded_gens:
            increment_counters(session, run.id, images_succeeded=len(succeeded_gens))
            record_usage_event(
                session,
                operation="image_generation",
                provider=succeeded_gens[0].provider,
                model=succeeded_gens[0].model,
                data_origin=run.data_origin,
                cost_status=CostStatus.UNKNOWN,
                cost_usd=None,
                images=len(succeeded_gens),
                workflow_run_id=run.id,
                stage_job_id=job.id,
                entity_id=idea_revision_id,
            )
            enqueue_stage_job(
                session,
                run,
                StageName.VISUAL_QA,
                entity_type="idea_revision",
                entity_id=idea_revision_id,
                input_refs={"idea_revision_id": str(idea_revision_id)},
                max_attempts=ctx.settings.ai_max_attempts,
                now=ctx.clock(),
            )
        else:
            enqueue_stage_job(
                session,
                run,
                StageName.PUBLISH_TO_REVIEW_FEED,
                entity_type="idea_revision",
                entity_id=idea_revision_id,
                input_refs={"idea_revision_id": str(idea_revision_id)},
                max_attempts=ctx.settings.ai_max_attempts,
                now=ctx.clock(),
            )
        return StageResult(output_refs={"generation_ids": [str(gen.id) for _, gen in linked]})


async def handle_visual_qa(
    ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob
) -> StageResult:
    assert job.entity_id is not None
    idea_revision_id = job.entity_id

    with ctx.sessions() as session, session.begin():
        if _is_canceled(session, run.id):
            return StageResult(output_refs={}, reason_code="canceled")
        revision = session.get(IdeaRevision, idea_revision_id)
        assert revision is not None
        spec = ProductIdeaSpecV1.model_validate(revision.spec)
        pending_visuals: list[tuple[UUID, str, str | None, str | None]] = []
        for vis, gen in _linked_generations(session, idea_revision_id):
            if gen.status == "succeeded" and vis.qa_status == "pending":
                out = (gen.outputs or [{}])[0]
                key = out.get("key") if isinstance(out, dict) else None
                mime = out.get("mime") if isinstance(out, dict) else None
                pending_visuals.append((vis.id, vis.role.value, key, mime))

    qa_failed_count = 0
    if pending_visuals:
        with ctx.sessions() as session, session.begin():
            if _is_canceled(session, run.id):
                return StageResult(output_refs={}, reason_code="canceled")
            est = estimate_gemini_cost(ctx.settings, run.provider_profile)
            reservation = reserve_budget(
                session,
                settings=ctx.settings,
                profile=run.provider_profile,
                amount_usd=est * len(pending_visuals),
                workflow_run_id=run.id,
                stage_job_id=job.id,
                run_budget_usd=run.budget_usd,
                now=ctx.clock(),
            )
            reservation_id = reservation.id

        total_actual = Decimal(0)
        any_unknown = False
        completed_calls = 0
        try:
            for vis_id, role_name, key, mime in pending_visuals:
                images: list[ProviderImage] = []
                if isinstance(key, str) and ctx.store.exists(key):
                    data = ctx.store.get(key)
                    img_mime = (
                        mime if mime in {"image/png", "image/jpeg", "image/webp"} else "image/png"
                    )
                    images.append(ProviderImage(data=data, mime=img_mime))

                brief_block = json.dumps(
                    {
                        "role": role_name,
                        "title_en": spec.title_en,
                        "style": spec.art_direction.style,
                        "palette": spec.art_direction.palette,
                    }
                )
                req = VisionRequest(
                    system_instruction=(
                        f"Evaluate generated {role_name} image against VisualQARubricV1 "
                        "(safe_region_ok, subject_count_ok, unwanted_text_or_watermark, matches_brief)."
                    ),
                    untrusted_data_blocks=[f"BRIEF:\n{brief_block}"],
                    response_json_schema=VisualQARubricV1.model_json_schema(),
                    max_output_tokens=512,
                    images=images,
                )
                res = await ctx.providers.vision.analyze(req)
                completed_calls += 1
                rubric = await validate_structured(res.raw_text, VisualQARubricV1)

                actual_cost, cost_status = compute_gemini_cost(
                    ctx.settings, res.usage, run.provider_profile
                )
                if actual_cost is None:
                    any_unknown = True
                else:
                    total_actual += actual_cost

                with ctx.sessions() as session, session.begin():
                    record_usage_event(
                        session,
                        operation="visual_qa",
                        provider=res.provider,
                        model=res.model,
                        data_origin=run.data_origin,
                        cost_status=cost_status,
                        cost_usd=actual_cost,
                        usage=res.usage,
                        workflow_run_id=run.id,
                        stage_job_id=job.id,
                        entity_id=vis_id,
                    )
                    vis_row = session.get(IdeaVisual, vis_id)
                    if vis_row is not None:
                        vis_row.qa = {
                            **rubric.model_dump(mode="json"),
                            "prompt_version": QA_PROMPT_VERSION,
                        }
                        vis_row.qa_status = rubric.verdict
                    if rubric.verdict in {"flagged", "failed"}:
                        qa_failed_count += 1
        except Exception:
            with ctx.sessions() as session, session.begin():
                if completed_calls > 0:
                    reconcile_reservation(
                        session,
                        reservation_id,
                        actual_usd=None if any_unknown else total_actual,
                        now=ctx.clock(),
                    )
                else:
                    release_reservation(session, reservation_id, now=ctx.clock())
            raise

        with ctx.sessions() as session, session.begin():
            reconcile_reservation(
                session,
                reservation_id,
                actual_usd=None if any_unknown else total_actual,
                now=ctx.clock(),
            )

    with ctx.sessions() as session, session.begin():
        if qa_failed_count:
            increment_counters(session, run.id, qa_failed=qa_failed_count)
        if not _is_canceled(session, run.id):
            enqueue_stage_job(
                session,
                run,
                StageName.PUBLISH_TO_REVIEW_FEED,
                entity_type="idea_revision",
                entity_id=idea_revision_id,
                input_refs={"idea_revision_id": str(idea_revision_id)},
                max_attempts=ctx.settings.ai_max_attempts,
                now=ctx.clock(),
            )
    return StageResult(output_refs={"checked_visuals": len(pending_visuals)})


async def handle_publish_to_review_feed(
    ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob
) -> StageResult:
    assert job.entity_id is not None
    idea_revision_id = job.entity_id
    instant = ctx.clock()

    with ctx.sessions() as session, session.begin():
        if _is_canceled(session, run.id):
            return StageResult(output_refs={}, reason_code="canceled")
        revision = session.get(IdeaRevision, idea_revision_id)
        assert revision is not None
        idea = session.get(ProductIdea, revision.idea_id)
        assert idea is not None

        visuals = list(
            session.scalars(
                select(IdeaVisual).where(IdeaVisual.idea_revision_id == idea_revision_id)
            )
        )
        passed_visuals = [v for v in visuals if v.qa_status == "passed"]
        reasons: list[str] = []
        if revision.validation_status != "passed":
            reasons.append("validation_not_passed")
        if not passed_visuals:
            reasons.append("no_passed_visual")

        if not reasons:
            idea.pipeline_status = IdeaPipelineStatus.REVIEW_READY
            idea.current_revision_id = idea_revision_id
            idea.updated_at = instant
            increment_counters(session, run.id, review_ready=1)
        else:
            idea.pipeline_status = IdeaPipelineStatus.NEEDS_REVIEW
            idea.current_revision_id = idea_revision_id
            idea.updated_at = instant
            record_event(
                session,
                run_id=run.id,
                stage_job_id=job.id,
                stage=StageName.PUBLISH_TO_REVIEW_FEED,
                entity_id=idea_revision_id,
                event_type="idea_needs_review",
                reason_code=",".join(reasons),
                now=instant,
            )
    return StageResult(
        output_refs={
            "pipeline_status": idea.pipeline_status.value,
            "reasons": reasons,
        }
    )


StageHandler = Callable[[StageContext, WorkflowRun, WorkflowStageJob], Awaitable[StageResult]]

STAGE_HANDLERS: dict[StageName, StageHandler] = {
    StageName.SELECT_CANDIDATES: handle_select_candidates,
    StageName.ENRICH: handle_enrich,
    StageName.MATCH_BLANK: handle_match_blank,
    StageName.PROPOSE: handle_propose,
    StageName.VALIDATE: handle_validate,
    StageName.GENERATE_VISUAL: handle_generate_visual,
    StageName.VISUAL_QA: handle_visual_qa,
    StageName.PUBLISH_TO_REVIEW_FEED: handle_publish_to_review_feed,
}


async def run_stage_job(ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob) -> StageResult:
    handler = STAGE_HANDLERS[job.stage]
    return await handler(ctx, run, job)
