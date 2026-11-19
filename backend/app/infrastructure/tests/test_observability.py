"""OpenTelemetry bootstrap is inert unless an exporter is configured."""

from __future__ import annotations

from fastapi import FastAPI
from opentelemetry import trace

from app.core.config import get_settings
from app.infrastructure.observability import instrument_app, setup_observability


def test_setup_is_a_no_op_without_an_exporter():
    settings = get_settings()
    assert not settings.applicationinsights_connection_string
    assert not settings.otel_console_exporter

    provider_before = trace.get_tracer_provider()
    assert setup_observability(settings) is False
    assert trace.get_tracer_provider() is provider_before


def test_instrument_app_leaves_the_app_untouched_when_disabled():
    app = FastAPI()
    instrument_app(app, get_settings())
    assert app.user_middleware == []
