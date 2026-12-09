"""Frozen Phase 2 routes; implemented by the assigned wave B owner."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.auth import authenticate
from app.schemas.ai import (
    AIProviderStatus,
    AIUsageItem,
)
from app.schemas.api import ErrorEnvelope, Page

router = APIRouter(responses={s: {"model": ErrorEnvelope} for s in [401, 403, 422, 501]})


@router.get(
    "/ai/providers/status",
    response_model=list[AIProviderStatus],
    dependencies=[Depends(authenticate)],
)
def get_ai_providers_status() -> list[AIProviderStatus]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get("/ai/usage", response_model=Page[AIUsageItem], dependencies=[Depends(authenticate)])
def get_ai_usage(
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[AIUsageItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")
