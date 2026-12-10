"""Local readiness checks. Calling this service never invokes a remote provider."""

from collections.abc import Callable
from datetime import datetime, timedelta
from importlib.util import find_spec
from pathlib import Path
from uuid import uuid4

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.settings import Settings, ai_live_ready
from app.models import (
    BlankRevision,
    MarketProduct,
    Source,
    SupplierSyncRun,
    utcnow,
)
from app.schemas.enums import AccessStatus, BlockerCode, DataOrigin, SupplierApproval
from app.schemas.setup import ConnectionProvider, LayraReadinessV1, ReadinessItemV1, SetupStatusV1
from app.setup.connections import budget_settings, connection_status
from app.setup.profiles import has_live_market_data
from app.setup.state import read_setting
from app.storage import LocalObjectStore


def migration_current(session: Session) -> bool:
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[2] / "migrations")
    )
    scripts = ScriptDirectory.from_config(config)
    return set(MigrationContext.configure(session.connection()).get_current_heads()) == set(
        scripts.get_heads()
    )


def setup_status(session: Session, settings: Settings) -> SetupStatusV1:
    readiness: list[ReadinessItemV1] = []

    def item(
        key: str, ok: bool | None, message: str, action: str, code: BlockerCode | None = None
    ) -> None:
        readiness.append(
            ReadinessItemV1(
                key=key, ok=ok, code=None if ok else code, message=message, action=action
            )
        )

    item("app", True, "Ứng dụng đang hoạt động.", "Không cần thao tác.")
    session.execute(select(1))
    item("db", True, "Kết nối cơ sở dữ liệu thành công.", "Không cần thao tác.")
    current = migration_current(session)
    item(
        "migration",
        current,
        "Migration hiện tại." if current else "Cơ sở dữ liệu chưa cập nhật.",
        "Chạy podnexus setup.",
    )
    heartbeat = read_setting(session, "worker_heartbeat", {})
    try:
        at = datetime.fromisoformat(heartbeat["at"])
        worker_ok = at.tzinfo is not None and timedelta(0) <= utcnow() - at <= timedelta(seconds=60)
    except (KeyError, TypeError, ValueError):
        worker_ok = False
    item(
        "worker",
        worker_ok,
        "Worker đang hoạt động." if worker_ok else "Heartbeat worker thiếu hoặc quá 60 giây.",
        "Kiểm tra podnexus logs và dịch vụ worker.",
    )
    key = f"setup/smoke/{uuid4().hex}"
    storage_ok = False
    try:
        store = LocalObjectStore(settings.object_storage_path)
        store.put(key, b"podnexus-local-smoke")
        storage_ok = store.get(key) == b"podnexus-local-smoke"
        store.delete(key)
    except OSError:
        pass
    item(
        "storage",
        storage_ok,
        "Lưu trữ sẵn sàng." if storage_ok else "Không đọc/ghi được lưu trữ.",
        "Kiểm tra quyền thư mục lưu trữ.",
    )
    market_count = (
        session.scalar(
            select(func.count())
            .select_from(MarketProduct)
            .join(Source)
            .where(
                Source.access_status == AccessStatus.APPROVED,
                MarketProduct.data_origin == DataOrigin.AUTHORIZED_LIVE,
            )
        )
        or 0
    )
    fixture_count = (
        session.scalar(
            select(func.count())
            .select_from(MarketProduct)
            .where(MarketProduct.data_origin == DataOrigin.FIXTURE)
        )
        or 0
    )
    item(
        "market",
        market_count > 0,
        f"Có {market_count} sản phẩm hợp lệ cho live; {fixture_count} SYNTHETIC fixture.",
        "Thu thập hoặc nhập dữ liệu thị trường có quyền sử dụng.",
        BlockerCode.BLOCKED_SOURCE_PERMISSION,
    )
    isolated = not has_live_market_data(session)
    item(
        "offline_isolation",
        isolated,
        "Có thể chạy offline (không có dữ liệu live)."
        if isolated
        else "Cơ sở dữ liệu đang chứa dữ liệu live; chạy offline bị khóa.",
        "Không cần thao tác."
        if isolated
        else "Chạy offline trên stack riêng: PODNEXUS_PROJECT=pod-offline và cổng khác.",
        None if isolated else BlockerCode.BLOCKED_SOURCE_PERMISSION,
    )
    providers: list[ConnectionProvider] = ["gemini", "printify", "muse"]
    connections = [connection_status(session, settings, p) for p in providers]
    for connection in connections:
        ready = connection.configured and connection.state == "connected"
        if connection.provider == "gemini":
            ready = (
                ready
                and ai_live_ready(settings)[0]
                and settings.ai_vision_provider == "gemini"
                and settings.ai_reasoning_provider == "gemini"
            )
        if connection.provider == "muse":
            ready = ready and settings.ai_image_provider == "muse"
        item(
            connection.provider,
            ready,
            connection.detail,
            connection.action,
            BlockerCode.BLOCKED_MUSE_AUTH
            if connection.provider == "muse"
            else BlockerCode.BLOCKED_NO_CREDENTIALS,
        )
    latest = session.scalar(
        select(SupplierSyncRun)
        .where(SupplierSyncRun.connector == "printify", SupplierSyncRun.status == "succeeded")
        .order_by(SupplierSyncRun.finished_at.desc())
        .limit(1)
    )
    fresh = bool(
        latest
        and latest.finished_at
        and latest.finished_at > utcnow() - timedelta(hours=settings.printify_sync_interval_hours)
    )
    item(
        "catalog",
        fresh,
        f"Đồng bộ Printify gần nhất: {latest.finished_at.isoformat() if latest and latest.finished_at else 'chưa có'}.",
        "Đồng bộ danh mục Printify.",
        BlockerCode.BLOCKED_NO_MATCH,
    )
    budget = budget_settings(session, settings)
    budget_ok = settings.ai_budget_unlimited or (
        all(
            v > 0
            for v in (
                budget.gemini_run_usd,
                budget.gemini_daily_usd,
                budget.gemini_max_call_usd,
                budget.muse_max_per_run,
                budget.muse_max_per_day,
            )
        )
        and budget.live_approved
    )
    item(
        "budgets",
        budget_ok,
        "Không giới hạn chi phí."
        if settings.ai_budget_unlimited
        else "Ngân sách được duyệt."
        if budget_ok
        else "Chưa duyệt ngân sách live.",
        "Mở /setup và duyệt hạn mức Gemini/Muse.",
        BlockerCode.BLOCKED_BUDGET,
    )
    geometry = (
        session.scalar(
            select(func.count())
            .select_from(BlankRevision)
            .where(
                BlankRevision.geometry_status == "verified",
                BlankRevision.approval_status == SupplierApproval.APPROVED,
                BlankRevision.data_origin.in_(
                    [DataOrigin.AUTHORIZED_LIVE, DataOrigin.AUTHORIZED_IMPORT]
                ),
            )
        )
        or 0
    )
    item(
        "geometry",
        geometry > 0,
        f"Có {geometry} phôi live có hình học đã xác minh.",
        "Đồng bộ phôi từ Printify (kích thước pixel chính thức).",
        BlockerCode.BLOCKED_GEOMETRY,
    )
    exporter = find_spec("app.artwork.layra_export") is not None
    item(
        "layra_exporter",
        exporter,
        "Bộ xuất Layra sẵn sàng." if exporter else "Bộ xuất Layra chưa cài đặt.",
        "Cài bản ứng dụng có bộ xuất Layra.",
    )
    item(
        "layra_importer",
        None,
        "Chờ kiểm chứng nhập Layra.",
        "Nhập gói và ghi nhận biên nhận thật.",
        BlockerCode.WAITING_LAYRA_IMPORT,
    )
    # offline_isolation only concerns the offline button; layra_importer is advisory.
    pilot_exempt = {"layra_importer", "offline_isolation"}
    blocking = [r for r in readiness if r.key not in pilot_exempt and r.ok is not True]
    return SetupStatusV1(
        connections=connections,
        readiness=readiness,
        budgets=budget,
        live_approved=budget.live_approved,
        can_run_pilot=not blocking,
        run_disabled_reason=f"{blocking[0].code or blocking[0].key}: {blocking[0].message}"
        if blocking
        else None,
        layra=LayraReadinessV1(exporter_ready=exporter),
    )


# Keep the documented seam at app.setup.service while avoiding import cycles.
async def run_doctor(
    sessions: Callable[[], Session], settings: Settings, *, live: bool
) -> "DoctorReportV1":
    from app.setup.doctor import run_doctor as doctor

    return await doctor(sessions, settings, live=live)


from app.setup.doctor import DoctorReportV1  # noqa: E402
