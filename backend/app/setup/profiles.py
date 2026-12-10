"""Profile policy shared by HTTP, CLI and the persisted scheduler."""

from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.settings import Settings, ai_live_ready
from app.models import CrawlRun, MarketProduct, Source, Supplier
from app.schemas.enums import (
    AccessStatus,
    DataOrigin,
    MarketMode,
    PipelineKind,
    ProviderProfile,
    RunProfile,
    SupplierApproval,
    WorkflowMode,
)
from app.schemas.workflow import DevelopmentRunCreate
from app.setup.connections import UNLIMITED_MUSE_PER_RUN, UNLIMITED_RUN_USD
from app.setup.errors import SetupError
from app.setup.state import read_setting


def has_live_market_data(session: Session) -> bool:
    """Return True if the DB contains any non-fixture market product or live crawl run."""
    if (
        session.scalar(
            select(MarketProduct.id).where(MarketProduct.data_origin != DataOrigin.FIXTURE).limit(1)
        )
        is not None
    ):
        return True
    return (
        session.scalar(
            select(CrawlRun.id)
            .where(or_(CrawlRun.mode == "live", CrawlRun.data_origin != DataOrigin.FIXTURE))
            .limit(1)
        )
        is not None
    )


def ensure_offline_isolated(session: Session) -> None:
    """Refuse offline/fixture seeding or execution when the DB holds live market data."""
    if has_live_market_data(session):
        raise SetupError(
            "BLOCKED_SOURCE_PERMISSION",
            "Cơ sở dữ liệu đang chứa dữ liệu live; không thể chạy offline chung.",
            "Chạy offline trên stack riêng: đặt PODNEXUS_PROJECT=pod-offline và cổng khác",
        )


def build_profile(
    session: Session, settings: Settings, profile: RunProfile | str
) -> DevelopmentRunCreate:
    profile = RunProfile(profile)
    if profile == RunProfile.LEGACY:
        raise SetupError(
            "invalid_profile",
            "Profile không được hỗ trợ.",
            "Chọn offline, pilot hoặc daily.",
            status=422,
        )
    offline = profile == RunProfile.OFFLINE
    if offline:
        ensure_offline_isolated(session)
    if not offline:
        if (
            not settings.gemini_api_key
            or not settings.gemini_api_key.get_secret_value().strip()
            or not settings.printify_api_token
            or not settings.printify_api_token.get_secret_value().strip()
            or not settings.ai_vision_model
            or not settings.ai_reasoning_model
            or settings.ai_vision_provider != "gemini"
            or settings.ai_reasoning_provider != "gemini"
        ):
            raise SetupError(
                "BLOCKED_NO_CREDENTIALS",
                "Thiếu cấu hình Gemini hoặc Printify.",
                "Mở /setup và lưu khóa cùng mô hình.",
            )
        if (
            settings.muse_provider != "host"
            or settings.ai_image_provider != "muse"
            or not settings.muse_host_token_file.is_file()
        ):
            raise SetupError(
                "BLOCKED_MUSE_AUTH",
                "Muse host chưa được cấu hình.",
                "Chạy setup và đăng nhập Muse.",
            )
        if not ai_live_ready(settings)[0] or not settings.ai_workflow_enabled:
            raise SetupError(
                "BLOCKED_NO_CREDENTIALS",
                "Gemini chưa sẵn sàng cho chế độ live.",
                "Mở /setup và lưu khóa Gemini.",
            )
        if not settings.ai_budget_unlimited and (
            not read_setting(session, "live_approved", False)
            or not settings.ai_gemini_max_cost_per_call_usd
            or settings.ai_gemini_max_cost_per_call_usd <= 0
            or settings.muse_max_submissions_per_run <= 0
            or settings.muse_max_submissions_per_day <= 0
        ):
            raise SetupError(
                "BLOCKED_BUDGET",
                "Chưa duyệt ngân sách và chế độ live.",
                "Mở /setup, duyệt hạn mức và bật live.",
            )
    origins = (
        [DataOrigin.FIXTURE]
        if offline
        else [DataOrigin.AUTHORIZED_LIVE, DataOrigin.AUTHORIZED_IMPORT]
    )
    source_ids = list(
        session.scalars(
            select(Source.id)
            .join(MarketProduct)
            .where(
                Source.access_status == AccessStatus.APPROVED,
                MarketProduct.data_origin.in_(origins),
            )
            .distinct()
        )
    )
    suppliers = list(
        session.scalars(
            select(Supplier.id).where(
                Supplier.approval_status == SupplierApproval.APPROVED,
                Supplier.data_origin.in_(origins),
            )
        )
    )
    if not source_ids and not offline:
        has_fixture = (
            session.scalar(
                select(MarketProduct.id)
                .where(MarketProduct.data_origin == DataOrigin.FIXTURE)
                .limit(1)
            )
            is not None
        )
        if has_fixture:
            raise SetupError(
                "BLOCKED_SOURCE_PERMISSION",
                "Chỉ có dữ liệu FIXTURE (SYNTHETIC); chạy live không được dùng dữ liệu mẫu.",
                "Thu thập hoặc nhập dữ liệu thị trường có quyền sử dụng.",
            )
    if not source_ids:
        raise SetupError(
            "BLOCKED_SOURCE_PERMISSION",
            "Chưa có dữ liệu thị trường đúng nguồn gốc.",
            "Nạp fixture SYNTHETIC cho offline hoặc thu thập nguồn được phép cho live.",
        )
    schedule = read_setting(session, "automation_schedule", {})
    target = settings.daily_idea_target if profile == RunProfile.DAILY else 1
    quota = int(schedule.get("production_quota", 1)) if profile == RunProfile.DAILY else 1
    maximum = (
        4
        if offline
        else UNLIMITED_MUSE_PER_RUN
        if settings.ai_budget_unlimited
        else settings.muse_max_submissions_per_run
    )
    return DevelopmentRunCreate(
        profile=profile,
        pipeline=PipelineKind.LAYER_FIRST,
        market_mode=MarketMode.EXISTING,
        mode=WorkflowMode.FIXTURE if offline else WorkflowMode.LIVE,
        provider_profile=ProviderProfile.MOCK if offline else ProviderProfile.CONFIGURED,
        market_source_ids=source_ids,
        supplier_ids=suppliers,
        market=settings.printify_target_market,
        target_ideas=target,
        max_artwork_ideas=quota,
        # Owner: a pilot looks at 2 products so results come back quickly.
        max_candidates=2 if profile == RunProfile.PILOT else min(200, max(5, target * 2)),
        max_images=maximum,
        max_muse_submissions=maximum,
        max_cost_usd=Decimal(0)
        if offline
        else UNLIMITED_RUN_USD
        if settings.ai_budget_unlimited
        else settings.ai_run_budget_usd,
        snapshot_cutoff=None,
        reuse_existing_crawl=True,
    )
