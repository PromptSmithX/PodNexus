from collections.abc import Callable
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.auth import authenticate, require_admin
from app.core.settings import Settings, get_settings
from app.db import get_session, session_factory
from app.schemas.errors import ArtworkErrorV1
from app.schemas.setup import (
    BudgetSettingsV1,
    ConnectionProvider,
    ConnectionStatusV1,
    ConnectionUpdateV1,
    SetupStatusV1,
)
from app.setup.connections import update_budgets, update_connection
from app.setup.doctor import probe_connection
from app.setup.errors import SetupError
from app.setup.service import setup_status

router = APIRouter(tags=["setup"])
STUB_ERRORS: dict[int | str, dict[str, Any]] = {501: {"model": ArtworkErrorV1}}
DB = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]
Sessions = Annotated[Callable[[], Session], Depends(session_factory)]


def setup_error(exc: SetupError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content=exc.error.model_dump(mode="json"))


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
def get_setup_status(session: DB, settings: Config) -> SetupStatusV1:
    return setup_status(session, settings)


@router.put(
    "/settings/connections/{provider}",
    response_model=ConnectionStatusV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
async def put_connection(
    provider: ConnectionProvider, body: ConnectionUpdateV1, session: DB, settings: Config
) -> ConnectionStatusV1 | JSONResponse:
    try:
        status = await update_connection(session, settings, provider, body)
        session.commit()
        return status
    except SetupError as exc:
        session.rollback()
        return setup_error(exc)


@router.post(
    "/settings/connections/{provider}/check",
    response_model=ConnectionStatusV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
async def check_connection(
    provider: ConnectionProvider, settings: Config, sessions: Sessions, live: bool = False
) -> ConnectionStatusV1:
    return await probe_connection(sessions, settings, provider, live=live)


@router.put(
    "/settings/budgets",
    response_model=BudgetSettingsV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
def put_budgets(body: BudgetSettingsV1, session: DB, settings: Config) -> BudgetSettingsV1:
    result = update_budgets(session, settings, body)
    session.commit()
    return result
