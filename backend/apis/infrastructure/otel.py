"""
OpenTelemetry + Azure Application Insights setup.

Configures three signal pipelines when a valid App Insights connection string
is present:

  1. **Traces** — Django, Psycopg2, Requests auto-instrumentation + custom
     GenAI spans created by ``usage_logging.log_token_usage``.
  2. **Metrics** — GenAI counters (token usage, LLM call count) and histograms
     (LLM latency) with ``user_id / project_id / task_type`` dimensions.
  3. **Logs** — Python ``logging`` records forwarded to App Insights so
     structured token-usage entries appear as ``traces`` / ``customEvents``.

All three are optional — if the connection string is missing or placeholder
the app runs without telemetry.
"""

import os
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Module-level handles populated by setup_otel() ──
# Other modules (e.g. usage_logging) import these and check for None before
# recording, so the app never fails when OTel is disabled.
_tracer = None
_meter = None

# Metrics instruments (created once in setup_otel, used by usage_logging)
llm_token_counter = None       # Counter: cumulative tokens
llm_call_counter = None        # Counter: number of LLM calls
llm_cost_counter = None        # Counter: estimated cost in USD
llm_latency_histogram = None   # Histogram: LLM call duration in ms


def get_tracer():
    """Return the app tracer, or None if OTel is not configured."""
    return _tracer


def get_meter():
    """Return the app meter, or None if OTel is not configured."""
    return _meter


def setup_otel():
    """Setup OpenTelemetry with Azure Application Insights.

    Safe to call at startup — silently skips when the connection string is
    absent or any OTel package is missing.
    """
    global _tracer, _meter
    global llm_token_counter, llm_call_counter, llm_cost_counter, llm_latency_histogram

    connection_string = os.getenv('APPLICATIONINSIGHTS_CONNECTION_STRING')
    has_azure = bool(connection_string) and not connection_string.endswith(
        '00000000-0000-0000-0000-000000000000'
    )

    # Local development has no connection string, so telemetry is invisible
    # while you work — you only find out what your instrumentation does after a
    # deploy. OTEL_CONSOLE_EXPORTER=true prints spans to the terminal instead,
    # giving the same feedback with no Azure resource and nothing leaving the
    # machine. Traces only: metrics and logs need the Azure exporters.
    console_traces = os.getenv('OTEL_CONSOLE_EXPORTER', '').strip().lower() in (
        '1', 'true', 'yes', 'on'
    )

    if not has_azure and not console_traces:
        logger.info("OpenTelemetry setup skipped - no valid Application Insights connection string")
        logger.info("To enable, set APPLICATIONINSIGHTS_CONNECTION_STRING in environment")
        logger.info("For local span output instead, set OTEL_CONSOLE_EXPORTER=true")
        return

    try:
        # ── Core imports ──
        try:
            from opentelemetry import trace, metrics
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
            from opentelemetry.sdk.metrics import MeterProvider
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
            from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
            from azure.monitor.opentelemetry.exporter import (
                AzureMonitorTraceExporter,
                AzureMonitorMetricExporter,
                AzureMonitorLogExporter,
            )
        except ImportError as e:
            logger.warning(f"OpenTelemetry packages not available: {e}")
            logger.info("Continuing without OpenTelemetry instrumentation")
            return

        # ── Resource (shared across all signals) ──
        resource = Resource.create({
            "service.name": os.getenv('WEBSITE_SITE_NAME', 'saramsa-backend'),
            "service.instance.id": os.getenv('HOSTNAME', 'localhost'),
            "service.version": os.getenv('APP_VERSION', '1.0.0'),
            "deployment.environment": os.getenv('ENVIRONMENT', 'development'),
        })

        # ── 1. Traces ──
        tracer_provider = TracerProvider(resource=resource)

        if has_azure:
            trace_exporter = AzureMonitorTraceExporter.from_connection_string(connection_string)
            tracer_provider.add_span_processor(BatchSpanProcessor(trace_exporter))

        if console_traces:
            # SimpleSpanProcessor, not Batch: print each span the moment it
            # ends. Batching would hold spans for seconds, which defeats the
            # point when you are watching a terminal after clicking something.
            from opentelemetry.sdk.trace.export import (
                ConsoleSpanExporter,
                SimpleSpanProcessor,
            )
            tracer_provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

        trace.set_tracer_provider(tracer_provider)
        _tracer = trace.get_tracer("saramsa.genai", "1.0.0")
        logger.info(
            "Traces pipeline configured (azure=%s console=%s)", has_azure, console_traces
        )

        # ── 2. Metrics ──
        # Azure-only: these exporters need the connection string. With console
        # mode alone there is nothing to attach them to, so they are skipped.
        if not has_azure:
            _instrument_django()
            _instrument_psycopg2()
            _instrument_requests()
            _instrument_celery()
            logger.info("OpenTelemetry setup completed — console span output only")
            return

        try:
            metric_exporter = AzureMonitorMetricExporter.from_connection_string(connection_string)
            metric_reader = PeriodicExportingMetricReader(
                metric_exporter,
                export_interval_millis=60_000,  # flush every 60s
            )
            meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
            metrics.set_meter_provider(meter_provider)
            _meter = metrics.get_meter("saramsa.genai", "1.0.0")

            # Create instruments
            llm_token_counter = _meter.create_counter(
                name="genai.token.usage",
                description="Cumulative token usage across all GenAI calls",
                unit="token",
            )
            llm_call_counter = _meter.create_counter(
                name="genai.calls",
                description="Number of GenAI LLM calls",
                unit="call",
            )
            llm_cost_counter = _meter.create_counter(
                name="genai.cost",
                description="Estimated cost of GenAI calls",
                unit="USD",
            )
            llm_latency_histogram = _meter.create_histogram(
                name="genai.latency",
                description="LLM call duration",
                unit="ms",
            )
            logger.info("Metrics pipeline configured (4 instruments)")
        except Exception as e:
            logger.warning(f"Metrics pipeline setup failed: {e}")

        # ── 3. Logs ──
        try:
            log_exporter = AzureMonitorLogExporter.from_connection_string(connection_string)
            logger_provider = LoggerProvider(resource=resource)
            logger_provider.add_log_record_processor(BatchLogRecordProcessor(log_exporter))

            otel_handler = LoggingHandler(
                level=logging.INFO,
                logger_provider=logger_provider,
            )
            try:
                from apis.observability.context import CorrelationIdFilter
                otel_handler.addFilter(CorrelationIdFilter())
            except Exception:
                pass
            logging.getLogger().addHandler(otel_handler)
            # App loggers use propagate=False, so attach the exporter to each
            # directly (they never reach root; no double-export).
            for _lg in list(logging.root.manager.loggerDict.values()):
                if isinstance(_lg, logging.Logger) and not _lg.propagate and _lg.handlers:
                    _lg.addHandler(otel_handler)

            # Break the OTel feedback loop: the Azure SDK and exporter log every
            # outbound HTTP call at INFO level. Those logs would flow through the
            # handler above, ship to App Insights, generate more SDK logs, and
            # peg CPU. Silence them at the source. Without this, celery workers
            # spend 100% CPU shipping noise about their own shipping and die.
            for noisy in (
                "azure.core.pipeline.policies.http_logging_policy",
                "azure.monitor.opentelemetry.exporter.export._base",
                "urllib3.connectionpool",
            ):
                logging.getLogger(noisy).setLevel(logging.WARNING)

            logger.info("Logs pipeline configured (root logger -> App Insights)")
        except Exception as e:
            logger.warning(f"Logs pipeline setup failed: {e}")

        # ── Auto-instrumentation ──
        _instrument_django()
        _instrument_psycopg2()
        _instrument_requests()
        _instrument_celery()

        logger.info("OpenTelemetry setup completed — traces, metrics, and logs enabled")

    except Exception as e:
        logger.error(f"Failed to setup OpenTelemetry: {e}")
        logger.info("Continuing without OpenTelemetry — basic logging is still active")


# ── Auto-instrumentors (isolated so one failure doesn't block others) ──

def _instrument_django():
    try:
        from opentelemetry.instrumentation.django import DjangoInstrumentor

        # Exclude ONLY `/` — Azure AlwaysOn's keep-warm ping, 288/day. It
        # returns a constant 200 and touches nothing, so its span can say
        # exactly one thing ("the process is running") that the access log
        # already says.
        #
        # /api/health/ is deliberately NOT excluded. It checks the database
        # and cache, so its span duration and status code are real signal — a
        # health check going from 200/50ms to 500/5000ms is early warning, and
        # excluding it would throw that away to save a few hundred rows a day
        # against a 5 GB free tier.
        #
        # Matched with re.search against `request.build_absolute_uri("?")` —
        # the FULL URI with a trailing "?", e.g. "https://host/?" — NOT
        # request.path. Path-anchored patterns like "^/$" read correctly,
        # match nothing, and disable the exclusion with no error anywhere.
        # `://[^/]+/\?$` pins "host root, nothing after it", so it cannot
        # swallow real endpoints. See apis/tests/test_liveness.py.
        #
        # setdefault, not assignment, so Azure app settings can override it
        # without a redeploy.
        os.environ.setdefault(
            "OTEL_PYTHON_DJANGO_EXCLUDED_URLS", r"://[^/]+/\?$"
        )

        DjangoInstrumentor().instrument()
        logger.info("Django instrumentation enabled")
    except Exception as e:
        logger.warning(f"Django instrumentation failed: {e}")


def _instrument_psycopg2():
    try:
        from opentelemetry.instrumentation.psycopg2 import Psycopg2Instrumentor
        Psycopg2Instrumentor().instrument(enable_commenter=False)
        logger.info("Psycopg2 instrumentation enabled")
    except Exception as e:
        logger.warning(f"Psycopg2 instrumentation failed: {e}")


def _instrument_requests():
    try:
        from opentelemetry.instrumentation.requests import RequestsInstrumentor
        RequestsInstrumentor().instrument()
        logger.info("Requests instrumentation enabled")
    except Exception as e:
        logger.warning(f"Requests instrumentation failed: {e}")


def _instrument_celery():
    try:
        from opentelemetry.instrumentation.celery import CeleryInstrumentor
        CeleryInstrumentor().instrument()
        logger.info("Celery instrumentation enabled")
    except Exception as e:
        logger.warning(f"Celery instrumentation failed: {e}")
