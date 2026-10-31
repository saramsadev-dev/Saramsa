"""Logging configuration shared by the API and the Celery workers (was the
``LOGGING`` dict in the Django settings)."""

from __future__ import annotations

import os
from logging.config import dictConfig

from apis.config import settings

_LOG_DIR = settings.BASE_DIR / "logs"
_LEVEL = "DEBUG" if settings.DEBUG else "INFO"


def _file_handler(filename: str) -> dict:
    return {
        "level": _LEVEL,
        "class": "concurrent_log_handler.ConcurrentRotatingFileHandler",
        "filename": str(_LOG_DIR / filename),
        "maxBytes": 10 * 1024 * 1024,  # 10 MB
        "backupCount": 3,
        "formatter": "verbose",
        "filters": ["correlation"],
    }


def _logger(handlers: list[str], level: str = "INFO") -> dict:
    return {"handlers": handlers, "level": level, "propagate": False}


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "correlation": {"()": "apis.observability.context.CorrelationIdFilter"},
    },
    "formatters": {
        "verbose": {"format": "{levelname} {asctime} {module} [{correlation_id}] {message}", "style": "{"},
        "simple": {"format": "{levelname} {message}", "style": "{"},
    },
    "handlers": {
        "console": {
            "level": "INFO",
            "class": "logging.StreamHandler",
            "formatter": "verbose",
            "filters": ["correlation"],
        },
        "api_file": _file_handler("api.log"),
        "celery_file": _file_handler("celery.log"),
    },
    "loggers": {
        "uvicorn": _logger(["console", "api_file"]),
        "uvicorn.error": _logger(["console", "api_file"]),
        "uvicorn.access": _logger(["console", "api_file"]),
        "apis.infrastructure.middleware": _logger(["console", "api_file"]),
        "apis.app": _logger(["console", "api_file"]),
        "apis.prompts": _logger(["console", "api_file"]),
        "apis.pipeline": _logger(["console", "api_file", "celery_file"]),
        "celery": _logger(["console", "celery_file"]),
        "celery.task": _logger(["console", "celery_file"]),
        "feedback_analysis": _logger(["console", "celery_file"]),
        "feedback_analysis.services": _logger(["console", "celery_file"], _LEVEL),
        "feedback_analysis.services.ml": _logger(["console", "celery_file"], _LEVEL),
        "feedback_analysis.services.ml.embedding_service": _logger(["console", "celery_file"]),
        "feedback_analysis.services.ml.local_sentiment_service": _logger(["console", "celery_file"]),
        "feedback_analysis.services.ml.local_processing_service": _logger(["console", "celery_file"]),
        "azure": _logger(["api_file"], "ERROR"),
        "azure.core.pipeline.policies.http_logging_policy": _logger(["api_file"], "ERROR"),
    },
    "root": {"handlers": ["console", "api_file"], "level": "INFO"},
}

_configured = False


def configure_logging(force: bool = False) -> None:
    global _configured
    if _configured and not force:
        return
    os.makedirs(_LOG_DIR, exist_ok=True)
    dictConfig(LOGGING)
    _configured = True
