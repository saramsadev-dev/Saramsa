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

from django.test import TestCase
from django.urls import reverse


class RootLivenessTest(TestCase):
    def test_root_returns_200_not_404(self):
        # The whole point: AlwaysOn must stop getting an error.
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)

    def test_root_is_reachable_by_name(self):
        self.assertEqual(reverse("root-liveness"), "/")

    def test_root_requires_no_authentication(self):
        # Azure's probe carries no credentials. A 401/403 here would be the
        # same problem as the 404 in a different costume.
        response = self.client.get("/")
        self.assertNotIn(response.status_code, (401, 403))

    def test_root_touches_no_database(self):
        # Liveness answers "is the process serving?" — nothing else.
        # /api/health/ is the deep check; this must never become one.
        with self.assertNumQueries(0):
            self.client.get("/")

    def test_health_check_is_still_separately_routed(self):
        # Guard against a future refactor collapsing the two. They answer
        # different questions and have very different costs.
        self.assertEqual(reverse("health-check"), "/api/health/")


class ProbeSpanExclusionTest(TestCase):
    """The probe-exclusion regexes match what OTel actually tests them against.

    OTel's Django middleware calls
    ``url_disabled(request.build_absolute_uri("?"))`` — the FULL absolute URI
    with a trailing "?", not ``request.path``. The first version of this
    exclusion used "^/$,^/api/health/$", which reads correctly, matches
    nothing, and disables the exclusion without any error. These tests run the
    real ExcludeList over realistic URIs so that failure mode is loud.
    """

    PATTERNS = [r"://[^/]+/\?$"]

    def _exclude_list(self):
        from opentelemetry.util.http import ExcludeList

        return ExcludeList(self.PATTERNS)

    def test_root_probe_is_excluded(self):
        excl = self._exclude_list()
        self.assertTrue(excl.url_disabled("https://saramsa-api-prod.azurewebsites.net/?"))

    def test_health_check_is_NOT_excluded(self):
        # Deliberate. /api/health/ checks the database and cache, so its span
        # duration and status are early warning — 200/50ms degrading to
        # 500/5000ms is exactly the signal you want a span for. Only the
        # information-free keep-warm ping on `/` is dropped.
        excl = self._exclude_list()
        self.assertFalse(
            excl.url_disabled("https://saramsa-api-prod.azurewebsites.net/api/health/?")
        )

    def test_real_endpoints_are_not_excluded(self):
        # The root pattern must pin "nothing after the host slash". If it were
        # loosened to something like "/\?$" it would swallow real traffic —
        # which is worse than not excluding anything, and just as silent.
        excl = self._exclude_list()
        for url in (
            "https://saramsa-api-prod.azurewebsites.net/api/work-items/?",
            "https://saramsa-api-prod.azurewebsites.net/api/feedback/analyses/?",
            "https://saramsa-api-prod.azurewebsites.net/api/auth/login/?",
        ):
            self.assertFalse(excl.url_disabled(url), f"wrongly excluded {url}")

    def test_patterns_here_match_the_ones_otel_is_given(self):
        # Pins these tests to the real value in otel.py, so editing one
        # without the other fails instead of quietly drifting.
        import os

        from apis.infrastructure.otel import _instrument_django  # noqa: F401

        os.environ.pop("OTEL_PYTHON_DJANGO_EXCLUDED_URLS", None)
        try:
            _instrument_django()
            configured = os.environ.get("OTEL_PYTHON_DJANGO_EXCLUDED_URLS", "")
        finally:
            os.environ.pop("OTEL_PYTHON_DJANGO_EXCLUDED_URLS", None)

        self.assertEqual(configured.split(","), self.PATTERNS)
