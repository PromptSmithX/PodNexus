import json
import os
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.settings import Settings
from app.schemas.enums import DataOrigin, WorkflowStatus
from app.setup import cli
from app.setup.errors import SetupError

ROOT = Path(__file__).resolve().parents[3]


def shell_executable(shell):
    if shell == "bash" and os.name == "nt":
        git = shutil.which("git")
        candidate = Path(git).resolve().parents[1] / "bin/bash.exe" if git else None
        if candidate and candidate.is_file():
            return str(candidate)
    return shutil.which(shell)


class FakeSession:
    def __init__(self, run):
        self.run = run

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    @contextmanager
    def begin(self):
        yield self

    def get(self, *args):
        return self.run

    def scalars(self, *args):
        return []


def fake_run(status="succeeded"):
    return SimpleNamespace(
        id=uuid4(),
        status=WorkflowStatus(status),
        data_origin=DataOrigin.FIXTURE,
        counters={"tasks_succeeded": 3},
        error=None,
    )


@pytest.mark.parametrize(
    "state,exit_code", [("succeeded", 0), ("blocked", 2), ("failed", 3), ("partial", 3)]
)
def test_run_uses_service_and_emits_one_json(monkeypatch, capsys, state, exit_code):
    run = fake_run(state)
    calls = []

    def start(session, settings, **kwargs):
        calls.append(kwargs)
        return run

    monkeypatch.setattr(cli, "start_run", start)
    code = cli.main(
        ["run", "--profile", "offline", "--json"],
        sessions=lambda: FakeSession(run),
        settings=Settings(),
    )
    data = json.loads(capsys.readouterr().out)
    assert code == exit_code and data["run_id"] == str(run.id)
    assert str(run.id) in data["url"] and data["counters"]["tasks_succeeded"] == 3
    assert len(calls) == 1 and calls[0]["profile"] == "offline"


def test_detach_and_timeout_are_distinct(monkeypatch, capsys):
    run = fake_run("running")
    monkeypatch.setattr(cli, "start_run", lambda *args, **kwargs: run)

    def factory():
        return FakeSession(run)

    assert (
        cli.main(
            ["run", "--profile", "offline", "--detach", "--json"],
            sessions=factory,
            settings=Settings(),
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["status"] == "running"
    assert (
        cli.main(
            ["run", "--profile", "offline", "--timeout", "0", "--json"],
            sessions=factory,
            settings=Settings(),
        )
        == 5
    )
    data = json.loads(capsys.readouterr().out)
    assert data["timeout"] and "status --run-id" in data["action"]


def test_resume_calls_shared_service(monkeypatch, capsys):
    run = fake_run()
    calls = []
    monkeypatch.setattr(cli, "resume_run", lambda *args, **kwargs: (calls.append(args[1]), run)[1])
    assert (
        cli.main(
            ["resume", "--run-id", str(run.id), "--json"],
            sessions=lambda: FakeSession(run),
            settings=Settings(),
        )
        == 0
    )
    assert calls == [run.id]
    assert json.loads(capsys.readouterr().out)["status"] == "succeeded"


def test_missing_credentials_returns_blocker_and_usage_returns_four(monkeypatch, capsys):
    def blocked(*args, **kwargs):
        raise SetupError("BLOCKED_NO_CREDENTIALS", "Thiếu khóa.", "Mở /setup.")

    monkeypatch.setattr(cli, "start_run", blocked)
    assert (
        cli.main(
            ["run", "--profile", "pilot", "--json"],
            sessions=lambda: FakeSession(None),
            settings=Settings(),
        )
        == 2
    )
    assert json.loads(capsys.readouterr().out)["code"] == "BLOCKED_NO_CREDENTIALS"
    assert cli.main(["run", "--profile", "invalid", "--json"]) == 4
    assert json.loads(capsys.readouterr().out)["code"] == "usage_error"


def test_command_errors_do_not_echo_exception_secrets(monkeypatch, capsys):
    def invalid(*args, **kwargs):
        raise ValueError("SYNTHETIC-private-credential")

    monkeypatch.setattr(cli, "start_run", invalid)
    assert (
        cli.main(
            ["run", "--profile", "offline", "--json"],
            sessions=lambda: FakeSession(None),
            settings=Settings(),
        )
        == 4
    )
    assert "SYNTHETIC" not in capsys.readouterr().out


def test_legacy_cli_dispatch_is_preserved(monkeypatch):
    import app.cli

    monkeypatch.setattr(cli, "main", lambda args: 5)
    with pytest.raises(SystemExit) as caught:
        app.cli.main(["run", "--profile", "offline"])
    assert caught.value.code == 5


@pytest.mark.parametrize("shell", ["bash", "powershell"])
def test_wrapper_help(shell, tmp_path):
    executable = shell_executable(shell)
    if not executable:
        pytest.skip(f"{shell} unavailable")
    command = (
        [executable, str(ROOT / "scripts/podnexus.sh"), "--help"]
        if shell == "bash"
        else [executable, "-NoProfile", "-File", str(ROOT / "scripts/podnexus.ps1"), "--help"]
    )
    result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "run --profile offline|pilot|daily" in result.stdout


@pytest.mark.parametrize("shell", ["bash", "powershell"])
@pytest.mark.parametrize(
    "arguments,expected",
    [
        (
            ["run", "--profile", "offline", "--json", "--timeout", "7"],
            [
                "exec",
                "-T",
                "api",
                "python",
                "-m",
                "app.cli",
                "run",
                "--profile",
                "offline",
                "--json",
                "--timeout",
                "7",
            ],
        ),
        (
            ["resume", "--run-id", "SYNTHETIC-id", "--detach"],
            [
                "exec",
                "-T",
                "api",
                "python",
                "-m",
                "app.cli",
                "resume",
                "--run-id",
                "SYNTHETIC-id",
                "--detach",
            ],
        ),
        (["logs"], ["logs", "--tail", "200", "api", "worker"]),
        (["stop"], ["stop"]),
    ],
)
def test_wrappers_map_arguments_and_exit_code(shell, arguments, expected, tmp_path):
    executable = shell_executable(shell)
    if not executable:
        pytest.skip(f"{shell} unavailable")
    output = tmp_path / "arguments.json"
    if shell == "powershell":
        stub = tmp_path / "docker.ps1"
        stub.write_text(
            "$args | ForEach-Object { [string]$_ } | ConvertTo-Json -Compress | Set-Content -LiteralPath $env:PODNEXUS_STUB_OUT\nexit 5\n"
        )
        command = [
            executable,
            "-NoProfile",
            "-File",
            str(ROOT / "scripts/podnexus.ps1"),
            *arguments,
        ]
    else:
        stub = tmp_path / "docker"
        stub.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "$PODNEXUS_STUB_OUT"\nexit 5\n')
        stub.chmod(0o700)
        command = [executable, str(ROOT / "scripts/podnexus.sh"), *arguments]
    env = {**os.environ, "PODNEXUS_DOCKER": str(stub), "PODNEXUS_STUB_OUT": str(output)}
    result = subprocess.run(
        command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 5, (result.stdout, result.stderr)
    recorded = (
        json.loads(output.read_text(encoding="utf-8-sig"))
        if shell == "powershell"
        else output.read_text().splitlines()
    )
    assert recorded == ["compose", "-p", "pod-final", *expected]


@pytest.mark.parametrize("shell", ["bash", "powershell"])
def test_setup_twice_preserves_environment_and_data_with_fake_docker(shell, tmp_path):
    executable = shell_executable(shell)
    if not executable:
        pytest.skip(f"{shell} unavailable")
    repo = tmp_path / "SYNTHETIC repo"
    scripts = repo / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(ROOT / "scripts/podnexus.ps1", scripts)
    shutil.copy(ROOT / "scripts/podnexus.sh", scripts)
    (repo / ".env.example").write_text(
        "POSTGRES_HOST_PORT=5432\nAPI_HOST_PORT=8000\nFRONTEND_HOST_PORT=3000\n"
    )
    sentinel = repo / "data/objects/SYNTHETIC-existing"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b"SYNTHETIC keep existing data")
    log = tmp_path / "docker-commands"
    if shell == "powershell":
        stub = tmp_path / "docker.ps1"
        stub.write_text(
            "($args -join ' ') | Add-Content -LiteralPath $env:PODNEXUS_STUB_OUT\nexit 0\n"
        )
        harness = tmp_path / "setup-harness.ps1"
        harness.write_text(
            "function Invoke-WebRequest { return @{ StatusCode = 200 } }\nfunction Get-NetTCPConnection { return $null }\n& $env:PODNEXUS_TEST_SCRIPT setup -NoMuse\nexit $LASTEXITCODE\n"
        )
        command = [executable, "-NoProfile", "-File", str(harness)]
    else:
        stub = tmp_path / "docker"
        stub.write_text(
            '#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$PODNEXUS_STUB_OUT"\nexit 0\n'
        )
        stub.chmod(0o700)
        curl = tmp_path / "curl"
        curl.write_text("#!/usr/bin/env bash\nexit 0\n")
        curl.chmod(0o700)
        command = [executable, str(scripts / "podnexus.sh"), "setup", "--no-muse"]
    env = {
        **os.environ,
        "PODNEXUS_DOCKER": str(stub),
        "PODNEXUS_CURL": str(tmp_path / "curl"),
        "PODNEXUS_STUB_OUT": str(log),
        "PODNEXUS_TEST_SCRIPT": str(scripts / "podnexus.ps1"),
        "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
    }
    first = subprocess.run(
        command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=45
    )
    assert first.returncode == 0, (first.stdout, first.stderr)
    assert "POSTGRES_HOST_PORT=55432" in (repo / ".env").read_text()
    (repo / ".env").write_text("POSTGRES_HOST_PORT=55433\nSYNTHETIC_KEEP=unchanged\n")
    secret_file = repo / "data/secrets/podnexus.env"
    secret_file.write_text("PRINTIFY_API_TOKEN='SYNTHETIC-preserve'\n")
    second = subprocess.run(
        command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=45
    )
    assert second.returncode == 0, (second.stdout, second.stderr)
    assert (repo / ".env").read_text() == "POSTGRES_HOST_PORT=55433\nSYNTHETIC_KEEP=unchanged\n"
    assert secret_file.read_text() == "PRINTIFY_API_TOKEN='SYNTHETIC-preserve'\n"
    assert sentinel.read_bytes() == b"SYNTHETIC keep existing data"
    commands = log.read_text(encoding="utf-8-sig").splitlines()
    assert sum("app.cli seed" in c for c in commands) == 2
    assert sum("up --build -d" in c for c in commands) == 2
    assert not any("down" in c or "reset" in c for c in commands)
