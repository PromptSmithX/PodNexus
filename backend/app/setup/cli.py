"""Operator CLI: application services create work; the existing worker executes it."""

import argparse
import asyncio
import contextlib
import json
import sys
import time
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from typing import Any, Never
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.settings import Settings, get_settings
from app.db import session_factory
from app.models import ArtworkPackage, ArtworkPlan, IdeaRevision, WorkflowRun, WorkflowStageJob
from app.setup.errors import SetupError
from app.setup.runs import resume_run, start_run
from app.setup.service import run_doctor
from app.storage import LocalObjectStore
from app.workflows.errors import WorkflowControlError

COMMANDS = {"doctor", "run", "status", "resume", "export"}
TERMINAL = {"succeeded": 0, "blocked": 2, "failed": 3, "partial": 3, "canceled": 3}


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise UsageError(message)


def parser() -> Parser:
    root = Parser(prog="podnexus")
    commands = root.add_subparsers(dest="command", required=True, parser_class=Parser)
    doctor = commands.add_parser(
        "doctor", help="Kiểm tra cục bộ; --live dùng quota Gemini đã duyệt"
    )
    doctor.add_argument("--live", action="store_true")
    doctor.add_argument("--json", action="store_true")
    for name in ("run", "resume", "status"):
        command = commands.add_parser(name)
        command.add_argument("--json", action="store_true")
        if name == "run":
            command.add_argument("--profile", choices=["offline", "pilot", "daily"], required=True)
            command.add_argument(
                "--product-id", type=UUID, action="append", help="Chỉ chạy các sản phẩm này"
            )
        else:
            command.add_argument("--run-id", type=UUID, required=name == "resume")
        if name != "status":
            command.add_argument("--detach", action="store_true")
            command.add_argument("--timeout", type=float, default=900)
    export = commands.add_parser("export")
    export.add_argument("--idea-id", type=UUID, required=True)
    export.add_argument("--out", type=Path)
    return root


def snapshot(session: Session, settings: Settings, run: WorkflowRun) -> dict[str, Any]:
    stages = [
        {"stage": job.stage.value, "state": job.state.value, "attempt": job.attempt}
        for job in session.scalars(
            select(WorkflowStageJob)
            .where(WorkflowStageJob.run_id == run.id)
            .order_by(WorkflowStageJob.created_at)
        )
    ]
    error = run.error if isinstance(run.error, dict) else {}
    code = error.get("code")
    if not code:
        for job in session.scalars(
            select(WorkflowStageJob).where(WorkflowStageJob.run_id == run.id)
        ):
            if isinstance(job.last_error, dict) and job.last_error.get("code"):
                code = job.last_error["code"]
                break
    return {
        "run_id": str(run.id),
        "status": run.status.value,
        "data_origin": run.data_origin.value,
        "url": f"{settings.public_ui_url.rstrip('/')}/development-runs/{run.id}",
        "counters": run.counters,
        "stages": stages,
        "code": code,
        "action": "Mở /setup để xử lý chặn, rồi dùng podnexus resume --run-id " + str(run.id)
        if run.status.value == "blocked"
        else None,
        "status_command": f"podnexus status --run-id {run.id}",
        "resume_command": f"podnexus resume --run-id {run.id}",
    }


def follow(
    sessions: Callable[[], Session],
    settings: Settings,
    run_id: UUID,
    *,
    timeout: float,
    detach: bool,
    json_output: bool,
) -> tuple[dict[str, Any], int]:
    deadline = time.monotonic() + timeout
    previous: str | None = None
    while True:
        with sessions() as session:
            run = session.get(WorkflowRun, run_id)
            if run is None:
                raise SetupError(
                    "not_found", "Không tìm thấy lượt chạy.", "Kiểm tra run-id.", status=404
                )
            data = snapshot(session, settings, run)
        if data["status"] in TERMINAL:
            return data, TERMINAL[data["status"]]
        if detach:
            return data, 0
        if time.monotonic() >= deadline:
            data["timeout"] = True
            data["action"] = (
                "Hết thời gian theo dõi; lượt chạy vẫn tiếp tục. " + data["status_command"]
            )
            return data, 5
        serialized = json.dumps(data, default=str)
        if not json_output and serialized != previous:
            print(
                f"{data['run_id']} {data['url']}\n{data['status']}: {json.dumps(data['counters'])}",
                flush=True,
            )
            previous = serialized
        time.sleep(2)


def export_idea(
    sessions: Callable[[], Session], settings: Settings, idea_id: UUID, out: Path | None
) -> dict[str, Any]:
    store = LocalObjectStore(settings.object_storage_path)
    with sessions() as session:
        package = session.scalar(
            select(ArtworkPackage)
            .where(
                ArtworkPackage.idea_id == idea_id,
                ArtworkPackage.status == "package_validated",
                ArtworkPackage.stale.is_(False),
            )
            .order_by(ArtworkPackage.version.desc())
            .limit(1)
        )
        package_id = package.id if package else None
        plan_id = session.scalar(
            select(ArtworkPlan.id)
            .join(IdeaRevision)
            .where(IdeaRevision.idea_id == idea_id, ArtworkPlan.status == "executable")
            .order_by(ArtworkPlan.revision.desc())
            .limit(1)
        )
    if package_id is None:
        if plan_id is None:
            raise SetupError(
                "package_unavailable",
                "Chưa có kế hoạch có thể xuất.",
                "Hoàn tất lượt chạy và kiểm tra QA.",
            )
        package_id = import_module("app.artwork.layra_export").export_package(
            sessions, settings, store, plan_id=plan_id
        )
    with sessions() as session:
        package = session.get(ArtworkPackage, package_id)
        if (
            not package
            or not package.zip_storage_key
            or package.status != "package_validated"
            or package.stale
        ):
            raise SetupError(
                "package_unavailable", "Gói chưa được xác minh.", "Hoàn tất QA trước khi xuất."
            )
        data = store.get(package.zip_storage_key)
    target = out or Path(f"{idea_id}.zip")
    target.write_bytes(data)
    return {
        "idea_id": str(idea_id),
        "package_id": str(package_id),
        "path": str(target),
        "size_bytes": len(data),
    }


def main(
    argv: list[str],
    *,
    sessions: Callable[[], Session] | None = None,
    settings: Settings | None = None,
) -> int:
    json_output = "--json" in argv
    try:
        args = parser().parse_args(argv)
        cfg = settings or get_settings()
        factory = sessions or session_factory()
        if args.command == "doctor":
            report = asyncio.run(run_doctor(factory, cfg, live=args.live))
            data = report.model_dump(mode="json")
            # Local diagnostics are successful when local infrastructure passed;
            # absent live credentials remain visible in the report.
            local = [
                r for r in report.status.readiness if r.key in {"app", "db", "migration", "storage"}
            ]
            code = (
                0 if (report.status.can_run_pilot if args.live else all(r.ok for r in local)) else 2
            )
        elif args.command == "export":
            data, code = export_idea(factory, cfg, args.idea_id, args.out), 0
        elif args.command == "status":
            with factory() as session:
                run = (
                    session.get(WorkflowRun, args.run_id)
                    if args.run_id
                    else session.scalar(
                        select(WorkflowRun).order_by(WorkflowRun.created_at.desc()).limit(1)
                    )
                )
                if run is None:
                    raise SetupError(
                        "not_found",
                        "Chưa có lượt chạy.",
                        "Dùng podnexus run --profile offline.",
                        status=404,
                    )
                data = snapshot(session, cfg, run)
                code = TERMINAL.get(data["status"], 0)
        else:
            if args.timeout < 0:
                raise UsageError("--timeout phải không âm")
            with contextlib.redirect_stdout(sys.stderr):
                with factory() as session, session.begin():
                    run = (
                        start_run(
                            session,
                            cfg,
                            profile=args.profile,
                            actor="cli",
                            idempotency_key=uuid4().hex,
                            product_ids=args.product_id,
                        )
                        if args.command == "run"
                        else resume_run(session, args.run_id, actor="cli")
                    )
                    run_id = run.id
            data, code = follow(
                factory,
                cfg,
                run_id,
                timeout=args.timeout,
                detach=args.detach,
                json_output=json_output,
            )
        print(
            json.dumps(data, ensure_ascii=False, default=str)
            if json_output
            else json.dumps(data, ensure_ascii=False, indent=2, default=str)
        )
        return code
    except SetupError as exc:
        print(json.dumps(exc.error.model_dump(mode="json"), ensure_ascii=False))
        return 2 if exc.error.code.startswith("BLOCKED_") else 4
    except UsageError as exc:
        print(json.dumps({"code": "usage_error", "message": str(exc)}, ensure_ascii=False))
        return 4
    except (SQLAlchemyError, OSError, ValueError, WorkflowControlError, ImportError):
        # Provider exception strings and DB connection strings may contain secrets.
        print(
            json.dumps(
                {
                    "code": "configuration_error",
                    "message": "Không thể thực hiện lệnh.",
                    "action": "Kiểm tra podnexus doctor và cấu hình cục bộ.",
                },
                ensure_ascii=False,
            )
        )
        return 4
