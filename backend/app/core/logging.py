import json
import logging
import re
from collections.abc import Mapping, MutableMapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import structlog

SENSITIVE = re.compile(
    r"password|passwd|secret|token|authorization|cookie|api[_-]?key|credential|signature|session|access[_-]?key|key[_-]?pair|(?:^|[_-])auth(?:$|[_-])",
    re.I,
)
URL_PATTERN = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s\"'<>]+")


def redact_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        host = parts.netloc.rsplit("@", 1)[-1]
        query = urlencode(
            [
                (key, "[REDACTED]" if SENSITIVE.search(key) else val)
                for key, val in parse_qsl(parts.query, keep_blank_values=True)
            ]
        )
        return urlunsplit((parts.scheme, host, parts.path, query, ""))
    except ValueError:
        return "[REDACTED URL]"


def redact(value: object) -> object:
    if isinstance(value, Mapping):
        return {
            str(key): "[REDACTED]" if SENSITIVE.search(str(key)) else redact(val)
            for key, val in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        value = URL_PATTERN.sub(lambda match: redact_url(match.group()), value)
        value = re.sub(r"(?i)(bearer\s+)\S+", r"\1[REDACTED]", value)
        return re.sub(
            r"(?i)((?:password|secret|token|cookie|authorization|api[_-]?key)\s*[:=]\s*)[^\s,;&]+",
            r"\1[REDACTED]",
            value,
        )
    return value


def redact_processor(logger: Any, method: str, event: MutableMapping[str, Any]) -> dict[str, Any]:
    return {
        key: "[REDACTED]" if SENSITIVE.search(key) else redact(val) for key, val in event.items()
    }


class JsonFormatter(logging.Formatter):
    """Also covers ordinary stdlib/uvicorn records, not just structlog events."""

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        try:
            decoded = json.loads(message)
        except (ValueError, TypeError):
            decoded = None
        event = decoded if isinstance(decoded, dict) else {"event": message}
        event.setdefault("timestamp", datetime.fromtimestamp(record.created, UTC).isoformat())
        event.setdefault("level", record.levelname.lower())
        if record.exc_info:
            event["exception"] = self.formatException(record.exc_info)
        return json.dumps(redact(event), default=str, ensure_ascii=False)


def configure_logging() -> None:
    logging.basicConfig(format="%(message)s", level=logging.INFO)
    for logger in (
        logging.getLogger(),
        logging.getLogger("uvicorn"),
        logging.getLogger("uvicorn.error"),
        logging.getLogger("uvicorn.access"),
    ):
        for handler in logger.handlers:
            handler.setFormatter(JsonFormatter())
    # Avoid third-party request logs containing complete sensitive query strings.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.add_log_level,
            structlog.processors.format_exc_info,
            redact_processor,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )
