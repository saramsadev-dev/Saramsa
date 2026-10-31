"""The `/` liveness route, and the property that makes it worth having.

Azure AlwaysOn pings `/` every 5 minutes. Before this route existed each ping
404'd and emitted four telemetry records; at 288 pings a day that was ~75% of
everything this service sent to App Insights, and the probe's result was 404
whether the app was healthy or not.

The route is only useful if it stays trivial. The zero-queries test below is
the one that matters: the obvious future mistake is someone "improving" this
endpoint by having it check the database, at which point AlwaysOn starts doing
288 Neon round-trips a day to answer a keep-warm ping.
"""

import contextlib
import os
import unittest

from sqlalchemy import event
from sqlalchemy.engine import Engine

from tests.base import DBTestCase


@contextlib.contextmanager
def _count_queries():
    """Count every SQL statement any engine executes inside the block
    (replacement for Django's assertNumQueries)."""
    statements = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(Engine, "before_cursor_execute", _record)
    try:
        yield statements
    finally:
        event.remove(Engine, "before_cursor_execute", _record)


class RootLivenessTest(DBTestCase):
    def test_root_returns_200_not_404(self):
        # The whole point: AlwaysOn must stop getting an error.
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)

    def test_root_is_reachable_by_name(self):
        # Django resolved this as reverse("root-liveness"); FastAPI names a
        # route after its endpoint function.
        self.assertEqual(self.client.app.url_path_for("root_liveness"), "/")

    def test_root_requires_no_authentication(self):
        # Azure's probe carries no credentials. A 401/403 here would be the
        # same problem as the 404 in a different costume.
        response = self.client.get("/")
        self.assertNotIn(response.status_code, (401, 403))

    def test_root_touches_no_database(self):
        # Liveness answers "is the process serving?" — nothing else.
        # /api/health/ is the deep check; this must never become one.
        self.client.get("/")  # warm-up: app start-up work is not the probe's
        with _count_queries() as statements:
            response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(statements, [])

    def test_health_check_is_still_separately_routed(self):
        # Guard against a future refactor collapsing the two. They answer
        # different questions and have very different costs.
        self.assertEqual(self.client.app.url_path_for("health_check"), "/api/health/")


class ProbeSpanExclusionTest(unittest.TestCase):
    """The probe-exclusion regexes match what OTel actually tests them against.

    OTel's ASGI middleware calls ``excluded_urls.url_disabled(url)`` with
    ``url = scheme + "://" + host + path`` — the FULL URL, not the path. (Under
    Django the middleware passed ``build_absolute_uri("?")``, with a trailing
    "?"; a first version of the exclusion used "^/$,^/api/health/$", which
    reads correctly, matches nothing, and disables the exclusion without any
    error.) These tests run the real ExcludeList over realistic URLs so that
    failure mode is loud.
    """

    PATTERNS = [r"://[^/]+/$"]

    def _exclude_list(self):
        from opentelemetry.util.http import ExcludeList

        return ExcludeList(self.PATTERNS)

    def test_root_probe_is_excluded(self):
        excl = self._exclude_list()
        self.assertTrue(excl.url_disabled("https://saramsa-api-prod.azurewebsites.net/"))

    def test_health_check_is_NOT_excluded(self):
        # Deliberate. /api/health/ checks the database and cache, so its span
        # duration and status are early warning — 200/50ms degrading to
        # 500/5000ms is exactly the signal you want a span for. Only the
        # information-free keep-warm ping on `/` is dropped.
        excl = self._exclude_list()
        self.assertFalse(
            excl.url_disabled("https://saramsa-api-prod.azurewebsites.net/api/health/")
        )

    def test_real_endpoints_are_not_excluded(self):
        # The root pattern must pin "nothing after the host slash". If it were
        # loosened to something like "/$" it would swallow real traffic —
        # which is worse than not excluding anything, and just as silent.
        excl = self._exclude_list()
        for url in (
            "https://saramsa-api-prod.azurewebsites.net/api/work-items/",
            "https://saramsa-api-prod.azurewebsites.net/api/feedback/analyses/",
            "https://saramsa-api-prod.azurewebsites.net/api/auth/login/",
        ):
            self.assertFalse(excl.url_disabled(url), f"wrongly excluded {url}")

    def test_patterns_here_match_the_ones_otel_is_given(self):
        # Pins these tests to the real value the ASGI middleware is built
        # with, so editing one without the other fails instead of quietly
        # drifting.
        from apis.infrastructure.otel import instrument_asgi_app

        saved = os.environ.pop("OTEL_PYTHON_FASTAPI_EXCLUDED_URLS", None)
        try:
            middleware = instrument_asgi_app(lambda scope, receive, send: None)
        finally:
            if saved is not None:
                os.environ["OTEL_PYTHON_FASTAPI_EXCLUDED_URLS"] = saved

        self.assertEqual(list(middleware.excluded_urls._excluded_urls), self.PATTERNS)

    def test_the_middleware_skips_the_root_probe_only(self):
        # End to end through the real middleware object: the URL it builds
        # from an ASGI scope is what the pattern is matched against.
        from opentelemetry.instrumentation.asgi import get_host_port_url_tuple

        from apis.infrastructure.otel import instrument_asgi_app

        middleware = instrument_asgi_app(lambda scope, receive, send: None)

        def url(path):
            scope = {"type": "http", "scheme": "https", "path": path,
                     "headers": [(b"host", b"saramsa-api-prod.azurewebsites.net")],
                     "server": ("saramsa-api-prod.azurewebsites.net", 443)}
            return get_host_port_url_tuple(scope)[2]

        self.assertTrue(middleware.excluded_urls.url_disabled(url("/")))
        self.assertFalse(middleware.excluded_urls.url_disabled(url("/api/health/")))
