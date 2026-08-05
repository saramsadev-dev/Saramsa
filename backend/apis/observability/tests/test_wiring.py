"""Guards on the wiring that telemetry depends on but never complains about.

Every call site in ``genai`` swallows exceptions so a telemetry fault can
never break a request. That is the right behaviour and also the reason this
file exists: when the observability modules moved out of ``apis/core/`` and
``apis/infrastructure/``, two deferred imports inside ``genai`` still pointed
at the old package. Both sit inside ``try/except: pass``, so nothing raised,
nothing logged — LLM spans and token metrics would simply have stopped
appearing in App Insights, with the app looking perfectly healthy.

These tests resolve those references explicitly. They assert wiring, not
telemetry behaviour: no exporter runs and no connection string is needed.
"""

import importlib
from unittest import mock

from django.conf import settings
from django.test import TestCase

from apis.observability.genai import log_token_usage


class DeferredImportTest(TestCase):
    """The imports hidden inside ``genai``'s except-guarded helpers resolve.

    These patch the *destination* module and assert the patch is reached.
    Importing that module from the test instead would prove nothing — it
    resolves whether or not ``genai`` points at it.
    """

    def test_genai_records_a_span_via_the_real_tracer_module(self):
        tracer = mock.MagicMock()

        with mock.patch("apis.infrastructure.otel.get_tracer", return_value=tracer):
            log_token_usage(task_type="unit-test", model="gpt-5-mini",
                            input_tokens=10, output_tokens=5)

        # A wrong import path raises inside the except-guard and this stays
        # at zero calls — the exact way the span would vanish in production.
        tracer.start_as_current_span.assert_called_once()

    def test_genai_increments_the_real_metric_instruments(self):
        counter = mock.MagicMock()

        with mock.patch("apis.infrastructure.otel.llm_call_counter", counter):
            log_token_usage(task_type="unit-test", model="gpt-5-mini",
                            input_tokens=10, output_tokens=5)

        counter.add.assert_called_once()

    def test_genai_reads_every_instrument_the_setup_defines(self):
        # Guards the other direction: an instrument renamed in otel.py but not
        # in genai.py leaves the metric permanently unrecorded.
        from apis.infrastructure import otel as otel_mod

        for instrument in (
            "llm_token_counter",
            "llm_call_counter",
            "llm_cost_counter",
            "llm_latency_histogram",
        ):
            self.assertTrue(
                hasattr(otel_mod, instrument),
                f"_record_otel_metrics reads otel.{instrument}, which no longer exists",
            )

    def test_log_token_usage_survives_a_teardown_with_no_otel(self):
        # The whole body is except-guarded; assert it stays a no-op rather
        # than raising when telemetry is unconfigured (the local-dev case).
        log_token_usage(
            user_id="u1",
            project_id="p1",
            task_type="unit-test",
            model="gpt-5-mini",
            input_tokens=10,
            output_tokens=5,
        )


class LoggingConfigTest(TestCase):
    """settings.LOGGING names the correlation filter by dotted string."""

    def test_correlation_filter_path_resolves(self):
        # A string path is invisible to import-time checks and to every
        # refactoring tool — a bad one surfaces as unformattable log records
        # at runtime, not as an ImportError at startup.
        path = settings.LOGGING["filters"]["correlation"]["()"]
        module_path, _, attr = path.rpartition(".")

        module = importlib.import_module(module_path)
        self.assertTrue(
            hasattr(module, attr),
            f"settings.LOGGING points at {path}, which does not exist",
        )

    def test_filter_stamps_every_field_the_formatter_reads(self):
        # 'verbose' interpolates {correlation_id}; a missing attribute makes
        # logging raise while formatting, inside the logging call itself.
        import logging

        from apis.observability.context import CorrelationIdFilter

        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname=__file__, lineno=1,
            msg="hello", args=(), exc_info=None,
        )
        CorrelationIdFilter().filter(record)

        for field in (
            "correlation_id", "analysis_id", "user_id", "organization_id",
            "environment", "release", "trace_id", "span_id",
        ):
            self.assertTrue(hasattr(record, field), f"filter did not set {field}")
