"""Process-wide logging: level, console format, and the request/job context on every line.

``LOG_FORMAT=text`` (default) prints ``time LEVEL logger message [key=value ...]``; ``json``
prints one JSON object per line. Both include the log context (``app.core.log_context``) and
any ``extra=`` fields. Application Insights receives the same records through the
OpenTelemetry handler added in ``app.infrastructure.observability``.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone

from app.core.config import Settings, get_settings
from app.core.log_context import ContextFilter

#: Attributes every LogRecord has; anything else on a record came from ``extra=`` or the context.
_STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime", "taskName"}
#: Libraries that log every HTTP request at INFO.
QUIET_LOGGERS = ("httpx", "httpcore", "openai", "urllib3", "azure", "hatchet_sdk", "grpc", "numba", "umap")
_MARK = "_saramsa_handler"


def _extras(record: logging.LogRecord) -> dict:
    return {k: v for k, v in vars(record).items() if k not in _STANDARD and not k.startswith("_")}


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        time = datetime.fromtimestamp(record.created, timezone.utc).strftime("%H:%M:%S")
        line = f"{time} {record.levelname:<7} {record.name}: {record.getMessage()}"
        extras = _extras(record)
        if extras:
            line += "  [" + " ".join(f"{k}={v}" for k, v in extras.items()) + "]"
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **_extras(record),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def context_filter() -> ContextFilter:
    return ContextFilter()


def configure_logging(settings: Settings | None = None) -> None:
    """Set the root level and add one console handler (once per process)."""
    settings = settings or get_settings()
    root = logging.getLogger()
    root.setLevel(settings.log_level.upper())
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    if any(getattr(h, _MARK, False) for h in root.handlers):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if settings.log_format == "json" else TextFormatter())
    handler.addFilter(context_filter())
    setattr(handler, _MARK, True)
    root.addHandler(handler)
