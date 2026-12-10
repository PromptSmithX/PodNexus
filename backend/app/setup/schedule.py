from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter
from sqlalchemy.orm import Session

from app.schemas.setup import AutomationScheduleV1
from app.setup.errors import SetupError
from app.setup.state import read_setting, save_setting


def get_schedule(session: Session) -> AutomationScheduleV1:
    saved = read_setting(session, "automation_schedule")
    return (
        AutomationScheduleV1.model_validate(saved)
        if saved
        else AutomationScheduleV1(
            enabled=False,
            profile="daily",
            cron="0 2 * * *",
            timezone="Asia/Ho_Chi_Minh",
            daily_idea_target=100,
            production_quota=1,
        )
    )


def put_schedule(
    session: Session, body: AutomationScheduleV1, *, actor: str
) -> AutomationScheduleV1:
    try:
        ZoneInfo(body.timezone)
        if (
            not croniter.is_valid(body.cron)
            or len(body.cron.split()) != 5
            or body.profile != "daily"
        ):
            raise ValueError()
    except (ZoneInfoNotFoundError, ValueError):
        raise SetupError(
            "invalid_schedule",
            "Lịch chạy không hợp lệ.",
            "Chọn profile daily, múi giờ IANA và cron 5 trường.",
            status=422,
        ) from None
    if body.enabled and read_setting(session, "live_pilot_passed", False) is not True:
        raise SetupError(
            "BLOCKED_BUDGET",
            "Chưa có pilot live thành công được ghi nhận.",
            "Hoàn tất pilot live trước khi bật lịch tự động.",
        )
    save_setting(session, "automation_schedule", body.model_dump(mode="json"), actor=actor)
    return body
