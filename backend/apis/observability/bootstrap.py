"""Single entry point for starting telemetry.

Every process that should report telemetry calls ``setup_observability()`` and
nothing else: the API (``apis/main.py``), each forked Celery worker and the
beat scheduler (``apis/infrastructure/celery.py``), and the celery_ops uvicorn
process (``start_celery.py``).

Startup order is the reason this exists rather than each caller invoking
``setup_otel()`` itself: the log pipeline attaches an export handler to the app
loggers, so the LOGGING config (``apis/logging_config.py``) has to be applied
first. HTTP request spans come from the ASGI middleware that
``apis.infrastructure.otel.instrument_asgi_app`` wraps around the FastAPI app.

Idempotent: a second call is a no-op. Celery emits ``worker_process_init`` per
forked child, and a process that has already initialised must not build a
second set of exporters.
"""

import logging
import threading

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_initialised = False


def setup_observability(*, configure_logs: bool = True) -> bool:
    """Start telemetry for this process. Returns True if it ran, False if
    already initialised.

    Parameters
    ----------
    configure_logs:
        Apply the LOGGING config first. Pass False only from a caller that has
        already configured logging.
    """
    global _initialised

    with _lock:
        if _initialised:
            logger.debug("Observability already initialised in this process")
            return False
        _initialised = True

    if configure_logs:
        try:
            from apis.logging_config import configure_logging

            configure_logging()
        except Exception:
            # Telemetry must never prevent a process from starting.
            logger.warning("Logging configuration failed during observability setup", exc_info=True)

    try:
        from apis.infrastructure.otel import setup_otel

        setup_otel()
    except Exception:
        logger.warning("Observability setup failed; continuing without it", exc_info=True)

    return True


def is_initialised() -> bool:
    """Whether this process has already started telemetry."""
    return _initialised


def _reset_for_tests() -> None:
    """Clear the initialised flag. Tests only."""
    global _initialised
    with _lock:
        _initialised = False
