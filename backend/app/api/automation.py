from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.auth import Admin, authenticate, require_admin
from app.api.setup import DB, STUB_ERRORS, setup_error
from app.schemas.setup import AutomationScheduleV1
from app.setup import schedule
from app.setup.errors import SetupError

router = APIRouter(tags=["automation"])


@router.get(
    "/automation/schedule",
    response_model=AutomationScheduleV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(authenticate)],
)
def get_schedule(session: DB) -> AutomationScheduleV1:
    return schedule.get_schedule(session)


@router.put(
    "/automation/schedule",
    response_model=AutomationScheduleV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
def put_schedule(
    body: AutomationScheduleV1, session: DB, admin: Admin
) -> AutomationScheduleV1 | JSONResponse:
    try:
        result = schedule.put_schedule(session, body, actor=admin.identity)
        session.commit()
        return result
    except SetupError as exc:
        session.rollback()
        return setup_error(exc)
