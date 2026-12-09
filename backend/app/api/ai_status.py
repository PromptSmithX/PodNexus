"""Sanitized AI provider readiness status and usage metrics routes."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import authenticate
from app.api.pagination import cursor_scope, paginate
from app.core.settings import Settings, ai_live_ready, get_settings
from app.db import get_session
from app.imagegen.provider import ProviderError, get_provider
from app.models import AIUsageEvent
from app.schemas.ai import AIProviderStatus, AIUsageItem, ProviderUsage
from app.schemas.api import ErrorEnvelope, Page

router = APIRouter(responses={s: {"model": ErrorEnvelope} for s in [401, 403, 422, 501]})
DB = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]


def _to_usage_item(row: AIUsageEvent) -> AIUsageItem:
    return AIUsageItem(
        id=row.id,
        operation=row.operation,
        provider=row.provider,
        model=row.model,
        workflow_run_id=row.workflow_run_id,
        stage_job_id=row.stage_job_id,
        usage=ProviderUsage(input_tokens=row.input_tokens, output_tokens=row.output_tokens),
        images=row.images,
        cost_usd=row.cost_usd,
        cost_status=row.cost_status,
        data_origin=row.data_origin,
        created_at=row.created_at,
    )


@router.get(
    "/ai/providers/status",
    response_model=list[AIProviderStatus],
    dependencies=[Depends(authenticate)],
)
async def get_ai_providers_status(settings: Config) -> list[AIProviderStatus]:
    live_ok, live_reasons = ai_live_ready(settings)

    vision_ready = (
        True if settings.ai_vision_provider == "mock" else live_ok
    )
    vision_reasons = [] if settings.ai_vision_provider == "mock" else list(live_reasons)

    reasoning_ready = (
        True if settings.ai_reasoning_provider == "mock" else live_ok
    )
    reasoning_reasons = [] if settings.ai_reasoning_provider == "mock" else list(live_reasons)

    if settings.ai_image_provider == "mock" or settings.muse_provider == "mock":
        image_ready = True
        image_reasons: list[str] = []
    else:
        try:
            async with asyncio.timeout(3):
                status = await get_provider(settings).action("status")
            conn = str(status.get("connection") or "")
            muse_state = str(status.get("muse4ai") or "")
            image_ready = conn == "connected" or muse_state == "ready"
            image_reasons = [] if image_ready else [f"muse_{muse_state or 'not_ready'}"]
        except (TimeoutError, ProviderError, ValueError):
            image_ready = False
            image_reasons = ["muse_unreachable"]

    return [
        AIProviderStatus(
            operation="vision",
            provider=settings.ai_vision_provider,
            model=settings.ai_vision_model,
            ready=vision_ready,
            reason_codes=vision_reasons,
        ),
        AIProviderStatus(
            operation="reasoning",
            provider=settings.ai_reasoning_provider,
            model=settings.ai_reasoning_model,
            ready=reasoning_ready,
            reason_codes=reasoning_reasons,
        ),
        AIProviderStatus(
            operation="image",
            provider=settings.ai_image_provider,
            model=None,
            ready=image_ready,
            reason_codes=image_reasons,
        ),
    ]


@router.get("/ai/usage", response_model=Page[AIUsageItem], dependencies=[Depends(authenticate)])
def get_ai_usage(
    session: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[AIUsageItem]:
    return paginate(
        session,
        select(AIUsageEvent),
        AIUsageEvent.created_at,
        AIUsageEvent.id,
        scope=cursor_scope("ai_usage"),
        limit=limit,
        cursor=cursor,
        convert=lambda row: _to_usage_item(row[0]),
        descending=True,
    )
