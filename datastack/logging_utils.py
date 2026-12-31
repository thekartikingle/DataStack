"""Structured JSON logging with credential redaction for DataStack (Milestone 12)."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Iterable

_PG_DSN_RE = re.compile(r"(postgres(?:ql)?://[^:\s/]+:)([^@\s]+)(@)", re.IGNORECASE)
_KV_SECRET_RE = re.compile(
    r"((?:password|passwd|api[_-]?key|x-api-key|token|secret|authorization)\s*[=:]\s*)(\S+)",
    re.IGNORECASE,
)


def redact_sensitive_text(text: str, *, secrets: Iterable[str] = ()) -> str:
    """Redact credentials, DSN passwords, and explicit secret values from log text."""
    out = str(text)
    for secret in secrets:
        if isinstance(secret, str) and len(secret) >= 4:
            out = out.replace(secret, "***REDACTED***")
    out = _PG_DSN_RE.sub(r"\1***REDACTED***\3", out)
    out = _KV_SECRET_RE.sub(r"\1***REDACTED***", out)
    return out


class JsonLogFormatter(logging.Formatter):
    """Formats operational log records as single-line JSON without sensitive payloads."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "severity": record.levelname,
            "component": getattr(record, "component", record.name),
            "operation": getattr(record, "operation", "log"),
            "outcome": getattr(record, "outcome", "info"),
            "message": redact_sensitive_text(record.getMessage()),
        }
        duration = getattr(record, "duration_seconds", None)
        if isinstance(duration, (int, float)):
            payload["duration_seconds"] = round(float(duration), 6)
        correlation_id = getattr(record, "correlation_id", None)
        if isinstance(correlation_id, str) and correlation_id:
            payload["correlation_id"] = correlation_id
        replay_run_id = getattr(record, "replay_run_id", None)
        if isinstance(replay_run_id, str) and replay_run_id:
            payload["replay_run_id"] = replay_run_id
        return json.dumps(payload, ensure_ascii=True, separators=(",", ":"))


def get_structured_logger(
    name: str = "datastack",
    *,
    level: int = logging.INFO,
) -> logging.Logger:
    """Return a logger writing structured JSON to stderr without duplicate handlers."""
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.propagate = False
    if not any(isinstance(getattr(h, "formatter", None), JsonLogFormatter) for h in logger.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
    return logger


def log_operational_event(
    logger: logging.Logger,
    level: int,
    *,
    component: str,
    operation: str,
    outcome: str,
    message: str,
    duration_seconds: float | None = None,
    correlation_id: str | None = None,
    replay_run_id: str | None = None,
    secrets: Iterable[str] = (),
) -> None:
    """Emit one redacted structured JSON log event."""
    safe_msg = redact_sensitive_text(message, secrets=secrets)
    extra: dict[str, object] = {
        "component": component,
        "operation": operation,
        "outcome": outcome,
    }
    if duration_seconds is not None:
        extra["duration_seconds"] = float(duration_seconds)
    if correlation_id:
        extra["correlation_id"] = correlation_id
    if replay_run_id:
        extra["replay_run_id"] = replay_run_id
    logger.log(level, safe_msg, extra=extra)
