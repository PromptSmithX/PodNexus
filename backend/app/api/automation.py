from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.auth import authenticate, require_admin
from app.api.setup import STUB_ERRORS, artwork_not_implemented
from app.schemas.setup import AutomationScheduleV1

router = APIRouter(tags=["automation"])


@router.get(
    "/automation/schedule",
    response_model=AutomationScheduleV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(authenticate)],
)
def get_schedule() -> JSONResponse:
    return artwork_not_implemented()


@router.put(
    "/automation/schedule",
    response_model=AutomationScheduleV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
def put_schedule(body: AutomationScheduleV1) -> JSONResponse:
    return artwork_not_implemented()
