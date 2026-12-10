from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.auth import authenticate, require_admin
from app.schemas.errors import ArtworkErrorV1
from app.schemas.setup import (
    BudgetSettingsV1,
    ConnectionProvider,
    ConnectionStatusV1,
    ConnectionUpdateV1,
    SetupStatusV1,
)

router = APIRouter(tags=["setup"])
STUB_ERRORS: dict[int | str, dict[str, Any]] = {501: {"model": ArtworkErrorV1}}


def artwork_not_implemented(
    *, run_id: UUID | None = None, task_id: UUID | None = None
) -> JSONResponse:
    error = ArtworkErrorV1(
        code="not_implemented",
        message="Chức năng chưa được triển khai.",
        action="Vui lòng chờ bản cập nhật tiếp theo.",
        run_id=run_id,
        task_id=task_id,
        retryable=False,
    )
    return JSONResponse(status_code=501, content=error.model_dump(mode="json"))


@router.get(
    "/setup/status",
    response_model=SetupStatusV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(authenticate)],
)
def get_setup_status() -> JSONResponse:
    return artwork_not_implemented()


@router.put(
    "/settings/connections/{provider}",
    response_model=ConnectionStatusV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
def put_connection(provider: ConnectionProvider, body: ConnectionUpdateV1) -> JSONResponse:
    return artwork_not_implemented()


@router.post(
    "/settings/connections/{provider}/check",
    response_model=ConnectionStatusV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
def check_connection(provider: ConnectionProvider, live: bool = False) -> JSONResponse:
    return artwork_not_implemented()


@router.put(
    "/settings/budgets",
    response_model=BudgetSettingsV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
def put_budgets(body: BudgetSettingsV1) -> JSONResponse:
    return artwork_not_implemented()
