"""OpenTelemetry bootstrap. Inert unless an exporter is configured."""

from app.infrastructure.observability.setup import instrument_app, is_enabled, setup_observability

__all__ = ["instrument_app", "is_enabled", "setup_observability"]
