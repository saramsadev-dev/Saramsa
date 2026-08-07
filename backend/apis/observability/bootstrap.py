"""Single entry point for starting telemetry.

Every process that should report telemetry calls ``setup_observability()`` and
nothing else. Four do today: the gunicorn API (``apis/wsgi.py``), each forked
Celery worker and the beat scheduler (``apis/infrastructure/celery.py``), and
the celery_ops uvicorn process (``start_celery.py``). ``apis/asgi.py`` calls it
too, so switching servers does not silently drop telemetry.

Startup order is the reason this exists rather than each caller invoking
``setup_otel()`` itself:

  * The log pipeline attaches an export handler to the app loggers, so Django's
    LOGGING config has to be applied first.
  * Django request spans come from a middleware inserted at
    ``settings.MIDDLEWARE[0]``, and ``WSGIHandler.__init__`` snapshots that list
    into a fixed chain. Instrumentation must therefore happen before any
    handler is constructed.

``django.setup()`` applies LOGGING without building a handler, which satisfies
both. Callers only need to invoke this before constructing their application
object.

Idempotent: a second call is a no-op. Celery emits ``worker_process_init`` per
forked child, and a process that has already initialised must not build a
second set of exporters.
"""

import logging
import threading

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_initialised = False


def setup_observability(*, django_setup: bool = True) -> bool:
    """Start telemetry for this process. Returns True if it ran, False if
    already initialised.

    Parameters
    ----------
    django_setup:
        Call ``django.setup()`` first so the LOGGING config is applied. Pass
        False only from a caller that has already done so.
    """
    global _initialised

    with _lock:
        if _initialised:
            logger.debug("Observability already initialised in this process")
            return False
        _initialised = True

    if django_setup:
        try:
            import django

            # Idempotent, so calling it here and again inside
            # get_wsgi_application()/get_asgi_application() is harmless.
            django.setup()
        except Exception:
            # Telemetry must never prevent a process from starting.
            logger.warning("django.setup() failed during observability setup", exc_info=True)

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
