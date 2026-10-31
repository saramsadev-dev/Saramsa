"""Guards on setup_observability(): idempotency, ordering, and coverage.

The properties tested here are the ones that fail quietly. A second
initialisation builds duplicate exporters rather than raising; an entry point
that forgets to call bootstrap simply reports nothing; and instrumenting after
a handler is built adds middleware to a list nothing reads again.
"""

import re
from pathlib import Path
from unittest import mock

from unittest import TestCase

from apis.observability import bootstrap

BACKEND_ROOT = Path(__file__).resolve().parents[3]


class IdempotencyTest(TestCase):
    def setUp(self):
        bootstrap._reset_for_tests()
        self.addCleanup(bootstrap._reset_for_tests)

    def test_first_call_runs_and_reports_it(self):
        with mock.patch("apis.infrastructure.otel.setup_otel") as setup_otel:
            self.assertTrue(bootstrap.setup_observability(configure_logs=False))
        setup_otel.assert_called_once()

    def test_second_call_is_a_no_op(self):
        # Celery fires worker_process_init per forked child. A process that
        # already has a pipeline must not build a second set of exporters.
        with mock.patch("apis.infrastructure.otel.setup_otel") as setup_otel:
            bootstrap.setup_observability(configure_logs=False)
            self.assertFalse(bootstrap.setup_observability(configure_logs=False))
            self.assertFalse(bootstrap.setup_observability(configure_logs=False))
        setup_otel.assert_called_once()

    def test_is_initialised_reflects_state(self):
        self.assertFalse(bootstrap.is_initialised())
        with mock.patch("apis.infrastructure.otel.setup_otel"):
            bootstrap.setup_observability(configure_logs=False)
        self.assertTrue(bootstrap.is_initialised())

    def test_a_failure_inside_setup_does_not_propagate(self):
        # Telemetry must never stop a process from starting.
        with mock.patch(
            "apis.infrastructure.otel.setup_otel", side_effect=RuntimeError("boom")
        ):
            self.assertTrue(bootstrap.setup_observability(configure_logs=False))

    def test_logging_config_runs_before_otel(self):
        # LOGGING has to be applied before the log export handler is attached.
        # (Was django.setup(), which applied LOGGING, in the Django era.)
        calls = []
        with mock.patch(
            "apis.logging_config.configure_logging",
            side_effect=lambda *a, **k: calls.append("logging"),
        ):
            with mock.patch(
                "apis.infrastructure.otel.setup_otel",
                side_effect=lambda: calls.append("otel"),
            ):
                bootstrap.setup_observability()
        self.assertEqual(calls, ["logging", "otel"])


class EntryPointCoverageTest(TestCase):
    """Every process entry point calls bootstrap, and the two servers call it
    before constructing their application object.

    Read as source rather than imported: these modules build a real
    application at import time, so importing them again would not re-run
    the ordering.
    """

    def _read(self, relative):
        return (BACKEND_ROOT / relative).read_text(encoding="utf-8")

    def test_asgi_app_calls_bootstrap_before_building_the_app(self):
        # apis/main.py replaced apis/wsgi.py + apis/asgi.py (Django). The
        # production app object is built by build_asgi_app().
        source = self._read("apis/main.py")
        start = source.index("def build_asgi_app(")
        setup = source.index("setup_observability()", start)
        build = source.index("create_app()", start)
        self.assertLess(setup, build, "bootstrap must run before the app is built")
        self.assertIn("app = build_asgi_app()", source)

    def test_legacy_asgi_module_reuses_the_bootstrapped_app(self):
        # apis.asgi:application is kept for old deployment commands; it must
        # be the bootstrapped app, not a second un-instrumented create_app().
        source = self._read("apis/asgi.py")
        self.assertIn("from apis.main import app", source)
        self.assertNotIn("create_app()", source)

    def test_celery_worker_and_beat_both_call_bootstrap(self):
        source = self._read("apis/infrastructure/celery.py")
        for signal in ("worker_process_init", "beat_init"):
            handler = re.search(
                rf"@{signal}\.connect\s*\ndef [^\n]+\n(?:[^\n]*\n)*?[^\n]*setup_observability\(\)",
                source,
            )
            self.assertIsNotNone(handler, f"{signal} handler does not call bootstrap")

    def test_start_celery_calls_bootstrap(self):
        self.assertIn("setup_observability()", self._read("start_celery.py"))

    def test_no_entry_point_still_calls_setup_otel_directly(self):
        # setup_otel() bypasses the ordering and the idempotency guard.
        for path in (
            "apis/main.py",
            "apis/asgi.py",
            "apis/infrastructure/celery.py",
            "start_celery.py",
        ):
            source = self._read(path)
            self.assertNotIn(
                "setup_otel()", source, f"{path} should call setup_observability() instead"
            )
