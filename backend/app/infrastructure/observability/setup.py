"""OpenTelemetry bootstrap.

Telemetry is on when ``APPLICATIONINSIGHTS_CONNECTION_STRING`` is set (traces,
metrics and logs go to Azure Monitor) or ``OTEL_CONSOLE_EXPORTER=true`` (spans
are printed locally; no metrics or logs). Otherwise every function here is a
no-op. Telemetry never stops a process from starting: failures are logged.
"""

from __future__ import annotations

import logging
import socket
import threading

from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.log_context import ContextFilter

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_initialised = False

# The Azure SDK logs every export request; shipping those logs would create more of them.
_NOISY_LOGGERS = (
    "azure.core.pipeline.policies.http_logging_policy",
    "azure.monitor.opentelemetry.exporter.export._base",
    "urllib3.connectionpool",
)


def _azure_connection_string(settings: Settings) -> str:
    value = settings.applicationinsights_connection_string.strip()
    # The all-zero instrumentation key is the placeholder used in templates.
    return "" if value.endswith("00000000-0000-0000-0000-000000000000") else value


def is_enabled(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return bool(_azure_connection_string(settings)) or settings.otel_console_exporter


def setup_observability(settings: Settings | None = None) -> bool:
    """Start telemetry for this process. Returns True when it is on. Idempotent."""
    global _initialised
    settings = settings or get_settings()
    if not is_enabled(settings):
        logger.info("OpenTelemetry disabled: set APPLICATIONINSIGHTS_CONNECTION_STRING or OTEL_CONSOLE_EXPORTER=true")
        return False
    with _lock:
        if _initialised:
            return True
        _initialised = True
    try:
        _configure(settings)
    except Exception:
        logger.warning("OpenTelemetry setup failed; continuing without it", exc_info=True)
    return True


def instrument_app(app: FastAPI, settings: Settings | None = None) -> None:
    """Record a server span per HTTP request. Call last in app setup so it wraps every middleware."""
    settings = settings or get_settings()
    if not is_enabled(settings):
        return
    from opentelemetry.instrumentation.asgi import OpenTelemetryMiddleware

    # Excludes only "/" (the platform keep-warm ping) by default.
    app.add_middleware(OpenTelemetryMiddleware, excluded_urls=settings.otel_excluded_urls)


def _configure(settings: Settings) -> None:
    from opentelemetry import metrics, trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor

    from app.infrastructure.observability import genai

    connection_string = _azure_connection_string(settings)
    resource = Resource.create(
        {
            "service.name": settings.otel_service_name,
            "service.instance.id": socket.gethostname(),
            "deployment.environment": settings.environment,
        }
    )

    tracer_provider = TracerProvider(resource=resource)
    if connection_string:
        from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter

        tracer_provider.add_span_processor(
            BatchSpanProcessor(AzureMonitorTraceExporter.from_connection_string(connection_string))
        )
    if settings.otel_console_exporter:
        # Print each span as it ends; batching would delay output while someone watches the terminal.
        tracer_provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(tracer_provider)

    if connection_string:
        from azure.monitor.opentelemetry.exporter import AzureMonitorLogExporter, AzureMonitorMetricExporter
        from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
        from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

        reader = PeriodicExportingMetricReader(
            AzureMonitorMetricExporter.from_connection_string(connection_string), export_interval_millis=60_000
        )
        metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))

        logger_provider = LoggerProvider(resource=resource)
        logger_provider.add_log_record_processor(
            BatchLogRecordProcessor(AzureMonitorLogExporter.from_connection_string(connection_string))
        )
        handler = LoggingHandler(level=logging.INFO, logger_provider=logger_provider)
        handler.addFilter(ContextFilter())  # request/job ids become custom dimensions
        logging.getLogger().addHandler(handler)
        for name in _NOISY_LOGGERS:
            logging.getLogger(name).setLevel(logging.WARNING)

    _instrument_libraries()
    genai.enable(with_metrics=bool(connection_string))
    logger.info("OpenTelemetry enabled", extra={"azure": bool(connection_string), "console": settings.otel_console_exporter})


def _instrument_libraries() -> None:
    try:
        from opentelemetry.instrumentation.psycopg2 import Psycopg2Instrumentor

        Psycopg2Instrumentor().instrument(enable_commenter=False)
    except Exception:
        logger.warning("Psycopg2 instrumentation failed", exc_info=True)
    try:
        from opentelemetry.instrumentation.requests import RequestsInstrumentor

        RequestsInstrumentor().instrument()
    except Exception:
        logger.warning("Requests instrumentation failed", exc_info=True)
