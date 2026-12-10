import os
import stat

import pytest
from structlog.testing import capture_logs

from app.core.secrets_file import read_secrets, write_secrets
from app.core.settings import Settings, get_settings


@pytest.fixture(autouse=True)
def isolate_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_secret_file_overrides_env_and_dotenv(tmp_path, monkeypatch):
    secret = tmp_path / "podnexus.env"
    dotenv = tmp_path / ".env"
    dotenv.write_text("AI_RUN_BUDGET_USD=1\nAI_LIVE_ENABLED=false\n", encoding="utf-8")
    secret.write_text(
        "AI_RUN_BUDGET_USD=3\nAI_LIVE_ENABLED=true\nDATABASE_URL=never-show-value\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PODNEXUS_SECRETS_FILE", str(secret))
    monkeypatch.setenv("AI_RUN_BUDGET_USD", "2")
    with capture_logs() as logs:
        settings = Settings(_env_file=dotenv)
    assert settings.ai_run_budget_usd == 3
    assert settings.ai_live_enabled
    output = str(logs)
    assert "DATABASE_URL" in output
    assert "never-show-value" not in output
    assert settings.database_url != "never-show-value"


def test_reload_add_change_remove_and_cache(tmp_path, monkeypatch):
    path = tmp_path / "secrets.env"
    monkeypatch.setenv("PODNEXUS_SECRETS_FILE", str(path))
    monkeypatch.setenv("GEMINI_API_KEY", "env-fixture-key")
    initial = get_settings()
    assert get_settings() is initial
    write_secrets({"GEMINI_API_KEY": "SYNTHETIC-saved-key"}, path)
    changed = get_settings()
    assert changed is not initial
    assert changed.gemini_api_key.get_secret_value() == "SYNTHETIC-saved-key"
    assert get_settings() is changed
    write_secrets({"GEMINI_API_KEY": "SYNTHETIC-longer-updated-key"}, path)
    assert get_settings().gemini_api_key.get_secret_value() == "SYNTHETIC-longer-updated-key"
    path.unlink()
    assert get_settings().gemini_api_key.get_secret_value() == "env-fixture-key"


def test_atomic_write_preserves_deletes_quotes_and_permissions(tmp_path):
    path = tmp_path / "nested" / "secrets.env"
    value = "SYNTHETIC-quote' slash\\ dollar${NOT_AN_ENV_VAR}\nsecond line"
    write_secrets({"GEMINI_API_KEY": value, "PRINTIFY_API_TOKEN": "SYNTHETIC-token"}, path)
    write_secrets({"PRINTIFY_API_TOKEN": None, "AI_LIVE_ENABLED": "false"}, path)
    assert read_secrets(path) == {"gemini_api_key": value, "ai_live_enabled": "false"}
    assert not list(path.parent.glob(".podnexus-*"))
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(ValueError):
        write_secrets({"DATABASE_URL": "forbidden"}, path)


def test_failed_replace_preserves_file(tmp_path, monkeypatch):
    path = tmp_path / "secrets.env"
    write_secrets({"AI_LIVE_ENABLED": "false"}, path)

    def fail(*args):
        raise OSError("SYNTHETIC failure")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        write_secrets({"AI_LIVE_ENABLED": "true"}, path)
    assert read_secrets(path)["ai_live_enabled"] == "false"
    assert not list(tmp_path.glob(".podnexus-*"))


def test_safe_defaults_and_empty_compose_values(tmp_path, monkeypatch):
    monkeypatch.setenv("PODNEXUS_SECRETS_FILE", str(tmp_path / "missing"))
    monkeypatch.setenv("AI_GEMINI_MAX_COST_PER_CALL_USD", "")
    settings = Settings(_env_file=None)
    assert settings.ai_gemini_max_cost_per_call_usd is None
    assert settings.muse_max_submissions_per_run == settings.muse_max_submissions_per_day == 0
    assert settings.printify_api_token is None
