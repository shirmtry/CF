"""Logging setup with secret sanitization and Windows-friendly rotation."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from store_assistant.config import Settings

_TOKEN_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Telegram Bot API tokens (optionally embedded in an API URL).
    (re.compile(r"bot\d{5,}:[A-Za-z0-9_-]{10,}"), "bot<REDACTED>"),
    # Credentials embedded in URLs (rtsp://user:pass@host, https://user:pass@host).
    (
        re.compile(r"(?i)\b(rtsps?|rtmps?|https?|udp|tcp)://[^/\s?#]+@"),
        r"\1://<REDACTED>@",
    ),
    # Keep the endpoint, drop vendor-specific query values and fragments.
    (re.compile(r"(?i)(\b(?:rtsps?|rtmps?|https?|udp|tcp)://[^\s?#]+)[?#]\S*"), r"\1"),
    # Authorization: Bearer <token>
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer <REDACTED>"),
    # key=value / key: value / "key": "value" style credentials.
    (
        re.compile(
            r"(?i)([\"']?)(api[_-]?key|token|secret|password|passwd|authorization|x-api-key|x-pos-signature|signature)\1"
            r"\s*[:=]\s*([\"']?)[^\s\"',;}]+(\3)"
        ),
        r"\1\2\1=\3<REDACTED>\4",
    ),
)

_LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
_MAX_SANITIZE_LENGTH = 4000


def sanitize_text(text: object, *, max_length: int = _MAX_SANITIZE_LENGTH) -> str:
    """Redact credentials/tokens from text destined for logs, DB errors or API responses."""
    value = str(text)
    for pattern, replacement in _TOKEN_PATTERNS:
        value = pattern.sub(replacement, value)
    if len(value) > max_length:
        value = value[:max_length] + "...<truncated>"
    return value


class SanitizingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:  # pragma: no cover - defensive
            rendered = str(record.msg)
        record.msg = sanitize_text(rendered)
        record.args = None
        return True


class _SanitizingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Exception tracebacks are appended after the message filters run.
        return sanitize_text(super().format(record))


def configure_logging(
    settings: Settings,
    *,
    level: str | None = None,
    filename: str = "store_assistant.log",
    stream: bool = False,
) -> Path:
    """Configure a rotating, sanitized log file under settings.log_dir.

    Safe to call multiple times: previously installed handlers are replaced.
    The same sanitized rotating handler is attached to the application logger
    and to uvicorn loggers so access/error logs cannot leak credentials or grow
    without bound. All paths stay inside the workspace.
    """
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    log_path = settings.log_dir / filename
    resolved_level = getattr(logging, str(level or settings.log_level or "INFO").upper(), logging.INFO)

    managed_loggers = (
        logging.getLogger("store_assistant"),
        logging.getLogger("uvicorn"),
        logging.getLogger("uvicorn.error"),
        logging.getLogger("uvicorn.access"),
    )
    stale: set[logging.Handler] = set()
    for target in managed_loggers:
        for handler in list(target.handlers):
            if getattr(handler, "_store_assistant_handler", False):
                target.removeHandler(handler)
                stale.add(handler)
    for handler in stale:
        try:
            handler.close()
        except Exception:
            pass

    formatter = _SanitizingFormatter(_LOG_FORMAT)
    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=max(1024, int(settings.log_max_bytes)),
        backupCount=max(0, int(settings.log_backup_count)),
        encoding="utf-8",
        delay=False,
    )
    file_handler.setFormatter(formatter)
    file_handler._store_assistant_handler = True  # type: ignore[attr-defined]
    handlers: list[logging.Handler] = [file_handler]

    if stream:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        stream_handler._store_assistant_handler = True  # type: ignore[attr-defined]
        handlers.append(stream_handler)

    logger = logging.getLogger("store_assistant")
    logger.setLevel(resolved_level)
    logger.propagate = False
    for handler in handlers:
        logger.addHandler(handler)

    # Uvicorn loggers receive the same sanitized rotating file handler. They
    # are configured before uvicorn starts with log_config=None so filters
    # cannot be bypassed by uvicorn's default logging configuration.
    for target in managed_loggers[1:]:
        target.setLevel(resolved_level)
        target.propagate = False
        for handler in handlers:
            target.addHandler(handler)

    # Defensive: sanitize any third-party handlers that may already exist.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(name)
        for handler in uv_logger.handlers:
            if not any(isinstance(f, SanitizingFilter) for f in handler.filters):
                handler.addFilter(SanitizingFilter())

    return log_path


def get_logger(name: str = "store_assistant") -> logging.Logger:
    return logging.getLogger(name if name.startswith("store_assistant") else f"store_assistant.{name}")
