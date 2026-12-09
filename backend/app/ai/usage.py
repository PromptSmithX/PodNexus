"""AI usage event recording and query helpers."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import AIUsageEvent, utcnow
from app.schemas.ai import ProviderUsage
from app.schemas.enums import CostStatus, DataOrigin


def record_usage_event(
    session: Session,
    *,
    operation: str,
    provider: str,
    model: str | None,
    data_origin: DataOrigin,
    cost_status: CostStatus,
    cost_usd: Decimal | None = None,
    usage: ProviderUsage | None = None,
    images: int | None = None,
    workflow_run_id: UUID | None = None,
    stage_job_id: UUID | None = None,
    entity_id: UUID | None = None,
) -> AIUsageEvent:
    event = AIUsageEvent(
        operation=operation,
        provider=provider,
        model=model,
        workflow_run_id=workflow_run_id,
        stage_job_id=stage_job_id,
        entity_id=entity_id,
        input_tokens=usage.input_tokens if usage else None,
        output_tokens=usage.output_tokens if usage else None,
        images=images,
        cost_usd=cost_usd,
        cost_status=cost_status,
        data_origin=data_origin,
        created_at=utcnow(),
    )
    session.add(event)
    session.flush()
    return event
