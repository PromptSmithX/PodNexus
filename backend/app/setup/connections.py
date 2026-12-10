"""Restricted settings writes; no provider response or exception is echoed."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.secrets_file import write_secrets
from app.core.settings import Settings
from app.imagegen.provider import HostProvider, ProviderError
from app.models import utcnow
from app.schemas.setup import (
    BudgetSettingsV1,
    ConnectionProvider,
    ConnectionStatusV1,
    ConnectionUpdateV1,
)
from app.setup.errors import SetupError
from app.setup.state import read_setting, save_setting

DEFAULT_CAPS = {
    "run_usd": "5",
    "daily_usd": "20",
    "call_usd": "1",
    "muse_run": "20",
    "muse_day": "100",
}


def connection_status(
    session: Session, settings: Settings, provider: ConnectionProvider
) -> ConnectionStatusV1:
    configured = {
        "gemini": bool(
            settings.gemini_api_key
            and settings.gemini_api_key.get_secret_value().strip()
            and settings.ai_vision_model
            and settings.ai_vision_model.strip()
            and settings.ai_reasoning_model
            and settings.ai_reasoning_model.strip()
        ),
        "printify": bool(
            settings.printify_api_token and settings.printify_api_token.get_secret_value().strip()
        ),
        "muse": settings.muse_provider == "host" and settings.muse_host_token_file.is_file(),
    }[provider]
    saved = read_setting(session, "connection_checks", {}).get(provider, {})
    return ConnectionStatusV1(
        provider=provider,
        configured=configured,
        state=saved.get("state", "unverified") if configured else "not_configured",
        last_checked_at=datetime.fromisoformat(saved["last_checked_at"])
        if saved.get("last_checked_at")
        else None,
        last_ok_at=datetime.fromisoformat(saved["last_ok_at"]) if saved.get("last_ok_at") else None,
        detail=saved.get(
            "detail",
            "Đã cấu hình; cần kiểm tra kết nối." if configured else "Chưa cấu hình kết nối.",
        ),
        action="Mở /setup để cấu hình hoặc kiểm tra kết nối.",
    )


def record_check(session: Session, status: ConnectionStatusV1) -> ConnectionStatusV1:
    saved = dict(read_setting(session, "connection_checks", {}))
    previous = saved.get(status.provider, {})
    status.last_checked_at = utcnow()
    if status.state == "connected":
        status.last_ok_at = status.last_checked_at
    elif previous.get("last_ok_at"):
        status.last_ok_at = datetime.fromisoformat(previous["last_ok_at"])
    saved[status.provider] = status.model_dump(mode="json")
    save_setting(session, "connection_checks", saved)
    return status


async def update_connection(
    session: Session, settings: Settings, provider: ConnectionProvider, body: ConnectionUpdateV1
) -> ConnectionStatusV1:
    updates: dict[str, str | None] = {}
    if provider == "muse":
        if body.secret is not None or body.settings:
            raise SetupError(
                "invalid_configuration",
                "Muse không dùng khóa API.",
                "Dùng đăng nhập Muse trên máy chủ.",
                status=422,
            )
        try:
            host = HostProvider(settings)
            await host.action("ensure")
            result = await host.action("status")
            if result.get("connection") != "ready":
                await host.action("login")
            status = connection_status(session, settings, provider)
            status.state = "connected" if result.get("connection") == "ready" else "needs_login"
            status.detail = (
                "Muse sẵn sàng."
                if status.state == "connected"
                else "Đã mở cửa sổ Muse4AI. Đăng nhập trong cửa sổ đó."
            )
        except (ProviderError, ValueError):
            status = connection_status(session, settings, provider)
            status.state = "error"
            status.detail = (
                r"Muse host chưa chạy. Chạy .\start.ps1 (không dùng -NoMuse) rồi bấm lại."
            )
        return record_check(session, status)
    allowed = {
        "gemini": {
            "AI_VISION_MODEL",
            "AI_REASONING_MODEL",
            "AI_VISION_PROVIDER",
            "AI_REASONING_PROVIDER",
        },
        "printify": set(),
    }[provider]
    if body.settings.keys() - allowed:
        raise SetupError(
            "invalid_configuration",
            "Thiết lập không được hỗ trợ.",
            "Kiểm tra tên thiết lập.",
            status=422,
        )
    for key, value in body.settings.items():
        if not value.strip() or (key.endswith("PROVIDER") and value != "gemini"):
            raise SetupError(
                "invalid_configuration",
                "Tên mô hình hoặc nhà cung cấp không hợp lệ.",
                "Nhập mô hình từ cấu hình Gemini.",
                status=422,
            )
        updates[key] = value.strip()
    if body.secret is not None:
        secret = body.secret.get_secret_value().strip()
        if not secret or any(c in secret for c in "\r\n\x00"):
            raise SetupError(
                "invalid_configuration",
                "Khóa kết nối không hợp lệ.",
                "Nhập khóa không trống trên một dòng.",
                status=422,
            )
        updates["GEMINI_API_KEY" if provider == "gemini" else "PRINTIFY_API_TOKEN"] = secret
    if provider == "gemini":
        for key, configured in (
            ("AI_VISION_MODEL", settings.ai_vision_model),
            ("AI_REASONING_MODEL", settings.ai_reasoning_model),
        ):
            if not (updates.get(key) or configured or "").strip():
                raise SetupError(
                    "invalid_configuration",
                    "Thiếu tên mô hình Gemini.",
                    "Nhập cả mô hình vision và reasoning.",
                    status=422,
                )
        updates.update(AI_VISION_PROVIDER="gemini", AI_REASONING_PROVIDER="gemini")
        # Saving Gemini is the operator's approval to run live; there is no separate budget
        # form. Hidden default caps still bound spend unless the operator set their own.
        updates.update(
            AI_LIVE_ENABLED="true",
            AI_WORKFLOW_ENABLED="true",
            AI_IMAGE_PROVIDER="muse",
            MUSE_PROVIDER="host",
        )
        for key, current, default in (
            ("AI_RUN_BUDGET_USD", settings.ai_run_budget_usd, DEFAULT_CAPS["run_usd"]),
            ("AI_DAILY_BUDGET_USD", settings.ai_daily_budget_usd, DEFAULT_CAPS["daily_usd"]),
            (
                "AI_GEMINI_MAX_COST_PER_CALL_USD",
                settings.ai_gemini_max_cost_per_call_usd,
                DEFAULT_CAPS["call_usd"],
            ),
            (
                "MUSE_MAX_SUBMISSIONS_PER_RUN",
                settings.muse_max_submissions_per_run,
                DEFAULT_CAPS["muse_run"],
            ),
            (
                "MUSE_MAX_SUBMISSIONS_PER_DAY",
                settings.muse_max_submissions_per_day,
                DEFAULT_CAPS["muse_day"],
            ),
        ):
            if not current or current <= 0:
                updates[key] = default
        save_setting(session, "live_approved", True)
    write_secrets(updates, settings.podnexus_secrets_file)
    # Instantiate with the explicit file path; never reuse cached pre-write credentials.
    fresh = Settings(podnexus_secrets_file=settings.podnexus_secrets_file)
    saved = dict(read_setting(session, "connection_checks", {}))
    saved.pop(provider, None)
    save_setting(session, "connection_checks", saved)
    return connection_status(session, fresh, provider)


def budget_settings(session: Session, settings: Settings) -> BudgetSettingsV1:
    return BudgetSettingsV1(
        gemini_run_usd=settings.ai_run_budget_usd,
        gemini_daily_usd=settings.ai_daily_budget_usd,
        gemini_max_call_usd=settings.ai_gemini_max_cost_per_call_usd or Decimal(0),
        muse_max_per_run=settings.muse_max_submissions_per_run,
        muse_max_per_day=settings.muse_max_submissions_per_day,
        live_approved=read_setting(session, "live_approved", False) is True,
    )


def update_budgets(
    session: Session, settings: Settings, body: BudgetSettingsV1
) -> BudgetSettingsV1:
    write_secrets(
        {
            "AI_RUN_BUDGET_USD": str(body.gemini_run_usd),
            "AI_DAILY_BUDGET_USD": str(body.gemini_daily_usd),
            "AI_GEMINI_MAX_COST_PER_CALL_USD": str(body.gemini_max_call_usd),
            "MUSE_MAX_SUBMISSIONS_PER_RUN": str(body.muse_max_per_run),
            "MUSE_MAX_SUBMISSIONS_PER_DAY": str(body.muse_max_per_day),
            "AI_LIVE_ENABLED": str(body.live_approved).lower(),
            "AI_WORKFLOW_ENABLED": str(body.live_approved).lower(),
            "AI_IMAGE_PROVIDER": "muse",
            "MUSE_PROVIDER": "host",
        },
        settings.podnexus_secrets_file,
    )
    save_setting(session, "live_approved", body.live_approved)
    return body
