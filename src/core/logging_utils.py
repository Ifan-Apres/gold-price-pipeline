import json
import logging
import os
import sys
from typing import Any

from src.core.config import now_utc_iso

_EXTRA_KEYS = (
    "source_id",
    "event",
    "latency_ms",
    "status",
    "valid_count",
    "quarantined_count",
    "error",
    "url",
)


class JsonLogFormatter(logging.Formatter):
    """Single-line structured JSON formatter for instant root-cause debugging."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp_utc": now_utc_iso(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in _EXTRA_KEYS:
            val = getattr(record, key, None)
            if val is not None:
                payload[key] = val

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False, default=str)


class SourceLoggerAdapter(logging.LoggerAdapter):
    def process(self, msg: str, kwargs: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        extra = dict(self.extra or {})
        if "extra" in kwargs and isinstance(kwargs["extra"], dict):
            extra.update(kwargs["extra"])
        kwargs["extra"] = extra
        return msg, kwargs


def get_logger(name: str, source_id: str | None = None, level: str | None = None) -> logging.Logger | SourceLoggerAdapter:
    logger = logging.getLogger(name)
    resolved_level = getattr(logging, (level or os.getenv("LOG_LEVEL", "INFO")).upper(), logging.INFO)
    logger.setLevel(resolved_level)

    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
        logger.propagate = False

    if source_id is not None:
        return SourceLoggerAdapter(logger, {"source_id": source_id})
    return logger
