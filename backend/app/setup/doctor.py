"""Explicit, bounded connection probes; local doctor does not use the network."""

import asyncio
from collections.abc import Awaitable, Callable
from decimal import Decimal

import httpx
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError
from app.ai.budget import (
    compute_gemini_cost,
    reconcile_reservation,
    reserve_budget,
    settle_failed_call,
)
from app.ai.registry import build_providers
from app.ai.usage import record_usage_event
from app.core.settings import Settings
from app.imagegen.provider import HostProvider, ProviderError
from app.schemas.ai import StructuredRequest, StructuredResult, VisionRequest
from app.schemas.enums import DataOrigin, ProviderProfile, WorkflowMode
from app.schemas.extraction import Contract
from app.schemas.setup import ConnectionProvider, ConnectionStatusV1, SetupStatusV1
from app.setup.connections import connection_status, record_check
from app.setup.state import read_setting


class DoctorReportV1(Contract):
    live: bool
    status: SetupStatusV1
    notes: list[str]


PROBE_RETRY_DELAYS = (2.0, 4.0)
probe_sleep = asyncio.sleep


def gemini_error_detail(code: str, model: str | None) -> str:
    """One honest Vietnamese reason per provider code; the code itself stays visible."""
    name = f" ({model})" if model else ""
    messages = {
        "budget_exceeded": "BLOCKED_BUDGET: Chưa đủ ngân sách được duyệt.",
        "auth": "Khóa Gemini sai hoặc hết quyền.",
        "model_not_found": f"Tên model không tồn tại hoặc không hỗ trợ{name}.",
        "unavailable": f"Google Gemini đang quá tải tạm thời{name}, thử lại sau ít phút.",
        "invalid_request": f"Tên model không tồn tại hoặc không hỗ trợ{name}.",
        "rate_limited": "Gemini đang giới hạn lượt gọi, thử lại sau.",
        "quota": "Gemini đã hết quota của khóa này.",
        "output_truncated": f"Gemini trả lời không đúng định dạng{name}.",
        "invalid_output": f"Gemini trả lời không đúng định dạng{name}.",
        "network": "Không gọi được Gemini (lỗi mạng).",
        "timeout": "Gemini không phản hồi kịp (hết thời gian chờ).",
        "disabled": "Gemini chưa được cấu hình đủ (khóa và hai tên model).",
        "content_blocked": f"Gemini từ chối yêu cầu kiểm tra{name}.",
    }
    return f"{messages.get(code, 'Gemini báo lỗi.')} [{code}]"


async def probe_connection(
    sessions: Callable[[], Session],
    settings: Settings,
    provider: ConnectionProvider,
    *,
    live: bool,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ConnectionStatusV1:
    with sessions() as session:
        status = connection_status(session, settings, provider)
        approved = read_setting(session, "live_approved", False) is True
    if not live:
        status.state = "unverified" if status.configured else "not_configured"
        status.detail = (
            "Đã kiểm tra cấu hình cục bộ; chưa gọi nhà cung cấp."
            if status.configured
            else "Chưa cấu hình kết nối."
        )
    elif not status.configured:
        status.state = "not_configured"
    else:
        try:
            if provider == "printify":
                assert settings.printify_api_token is not None
                # Fixed official endpoint prevents credentials being sent to a configured third-party URL.
                async with httpx.AsyncClient(
                    transport=transport, timeout=10, follow_redirects=False, trust_env=False
                ) as client:
                    response = await client.get(
                        "https://api.printify.com/v1/catalog/blueprints.json",
                        headers={
                            "Authorization": "Bearer "
                            + settings.printify_api_token.get_secret_value(),
                            "User-Agent": settings.printify_user_agent,
                        },
                    )
                    response.raise_for_status()
                    if not isinstance(response.json(), list):
                        raise ValueError("invalid catalog response")
            elif provider == "muse":
                result = await HostProvider(settings, transport=transport).action("status")
                if result.get("connection") != "ready":
                    raise ProviderError("needs_login")
            else:
                failed_model = None
                cap = settings.ai_gemini_max_cost_per_call_usd
                if not settings.ai_budget_unlimited and (
                    not approved
                    or cap is None
                    or cap <= 0
                    or settings.ai_run_budget_usd < cap
                    or settings.ai_daily_budget_usd < cap
                ):
                    raise AIProviderError("budget_exceeded")
                providers = build_providers(
                    settings, ProviderProfile.CONFIGURED, mode=WorkflowMode.LIVE
                )
                # Probe both configured models; 1024 tokens leaves room for Gemini 3.x thinking.
                probe = {
                    "system_instruction": 'Return only {"ok":true}.',
                    "untrusted_data_blocks": [],
                    "response_json_schema": {
                        "type": "object",
                        "properties": {"ok": {"type": "boolean"}},
                        "required": ["ok"],
                        "additionalProperties": False,
                    },
                    "max_output_tokens": 1024,
                }
                calls: tuple[tuple[str | None, Callable[[], Awaitable[StructuredResult]]], ...] = (
                    (
                        settings.ai_vision_model,
                        lambda: providers.vision.analyze(VisionRequest(**probe, images=[])),
                    ),
                    (
                        settings.ai_reasoning_model,
                        lambda: providers.reasoning.generate(StructuredRequest(**probe)),
                    ),
                )
                for model, call in calls:
                    failed_model = model
                    # Google returns transient 503s on new models; retry before reporting.
                    for attempt in range(len(PROBE_RETRY_DELAYS) + 1):
                        with sessions() as session, session.begin():
                            reservation = reserve_budget(
                                session,
                                settings=settings,
                                profile=ProviderProfile.CONFIGURED,
                                amount_usd=cap or Decimal(0),
                            )
                            reservation_id = reservation.id
                        try:
                            result_json = await call()
                            if result_json.parsed_json != {"ok": True}:
                                raise AIProviderError("invalid_output")
                        except Exception as exc:
                            with sessions() as session, session.begin():
                                settle_failed_call(
                                    session,
                                    reservation_id,
                                    exc,
                                    profile=ProviderProfile.CONFIGURED,
                                )
                            if (
                                isinstance(exc, AIProviderError)
                                and exc.retryable
                                and attempt < len(PROBE_RETRY_DELAYS)
                            ):
                                await probe_sleep(PROBE_RETRY_DELAYS[attempt])
                                continue
                            raise
                        break
                    with sessions() as session, session.begin():
                        actual, cost_status = compute_gemini_cost(
                            settings, result_json.usage, ProviderProfile.CONFIGURED
                        )
                        reconcile_reservation(session, reservation_id, actual_usd=actual)
                        record_usage_event(
                            session,
                            operation="setup_probe",
                            provider="gemini",
                            model=result_json.model,
                            data_origin=DataOrigin.AUTHORIZED_LIVE,
                            cost_status=cost_status,
                            cost_usd=actual,
                            usage=result_json.usage,
                        )
                failed_model = None
            status.state = "connected"
            status.detail = "Kiểm tra kết nối thành công."
        except AIProviderError as exc:
            status.state = "error"
            status.detail = gemini_error_detail(exc.code, failed_model)
        except ProviderError:
            status.state = "needs_login"
            status.detail = "BLOCKED_MUSE_AUTH: Kiểm tra Muse host và đăng nhập."
        except (httpx.HTTPError, ValueError, OSError):
            status.state = "error"
            status.detail = (
                "BLOCKED_NO_CREDENTIALS: Kiểm tra kết nối, quyền catalog.read và khóa cấu hình."
            )
    # Local checks must not erase a successful live check or assert live readiness.
    if not live:
        return status
    with sessions() as session, session.begin():
        return record_check(session, status)


async def run_doctor(
    sessions: Callable[[], Session], settings: Settings, *, live: bool
) -> DoctorReportV1:
    from app.setup.service import setup_status

    if live:
        for provider in ("printify", "gemini", "muse"):
            await probe_connection(sessions, settings, provider, live=True)
    with sessions() as session:
        status = setup_status(session, settings)
    return DoctorReportV1(
        live=live,
        status=status,
        notes=[
            "Live: Printify 1 GET, Gemini tối đa 16 token trong ngân sách đã duyệt, Muse chỉ /pod/status."
            if live
            else "Chỉ kiểm tra cục bộ; không gọi API trả phí hoặc mạng.",
            "Layra importer vẫn đang chờ kiểm chứng.",
        ],
    )
