"""Restricted dotenv settings source and atomic writer. Never log values."""

import os
import tempfile
from pathlib import Path

import structlog
from dotenv import dotenv_values

ALLOWED_KEYS = frozenset(
    {
        "GEMINI_API_KEY",
        "PRINTIFY_API_TOKEN",
        "AI_LIVE_ENABLED",
        "AI_WORKFLOW_ENABLED",
        "AI_VISION_PROVIDER",
        "AI_REASONING_PROVIDER",
        "AI_IMAGE_PROVIDER",
        "AI_VISION_MODEL",
        "AI_REASONING_MODEL",
        "AI_BUDGET_UNLIMITED",
        "AI_DAILY_BUDGET_USD",
        "AI_RUN_BUDGET_USD",
        "AI_GEMINI_MAX_COST_PER_CALL_USD",
        "AI_GEMINI_PRICE_INPUT_PER_MTOK_USD",
        "AI_GEMINI_PRICE_OUTPUT_PER_MTOK_USD",
        "MUSE_PROVIDER",
        "MUSE_MAX_SUBMISSIONS_PER_RUN",
        "MUSE_MAX_SUBMISSIONS_PER_DAY",
        "ARTWORK_MAX_OPTIONS_PER_LAYER",
        "MUSE_MAX_REPEAT",
        "MUSE_MAX_IN_FLIGHT",
        "WORKFLOW_SKIP_PHOTO_UPLOAD",
    }
)


def secrets_path() -> Path:
    return Path(os.environ.get("PODNEXUS_SECRETS_FILE", "data/secrets/podnexus.env"))


def read_secrets(path: Path) -> dict[str, str]:
    values = dotenv_values(path, encoding="utf-8", interpolate=False)
    for key in values.keys() - ALLOWED_KEYS:
        structlog.get_logger().warning("ignored_secret_setting", key=key)
    return {k.lower(): v for k, v in values.items() if k in ALLOWED_KEYS and v is not None}


def write_secrets(updates: dict[str, str | None], path: Path) -> None:
    if updates.keys() - ALLOWED_KEYS:
        raise ValueError("unsupported secret setting key")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    values = dict(dotenv_values(path, encoding="utf-8", interpolate=False))
    for key, value in updates.items():
        if value is None:
            values.pop(key, None)
        else:
            values[key] = value

    # Single-quoted dotenv values escape backslashes and quotes; interpolation is disabled.
    def quote(value: str) -> str:
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"

    body = "".join(f"{k}={quote(v)}\n" for k, v in sorted(values.items()) if v is not None)
    fd, filename = tempfile.mkstemp(prefix=".podnexus-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(filename, 0o600)
        os.replace(filename, path)
    finally:
        if os.path.exists(filename):
            os.unlink(filename)
