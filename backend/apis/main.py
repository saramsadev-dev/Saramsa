"""FastAPI application factory and the ASGI entry point.

Run with:  uvicorn apis.main:app            (production: gunicorn -k uvicorn.workers.UvicornWorker)

Route paths, trailing slashes, status codes and response bodies match the old
Django/DRF API exactly, so the frontend talks to either backend unchanged.
"""

from __future__ import annotations

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from apis.config import settings
from apis.core.exceptions import register_exception_handlers
from apis.core.routing import use_django_route_matching
from apis.observability.bootstrap import setup_observability


def _include_routers(app: FastAPI) -> None:
    from apis.views import router as core_router
    from authentication.routers import router as auth_router
    from billing.routers import router as billing_router
    from feedback_analysis.routers import insights_router as feedback_insights_router
    from feedback_analysis.routers import router as feedback_router
    from integrations.routers import router as integrations_router
    from work_items.routers import insights_router as work_items_insights_router
    from work_items.routers import router as work_items_router

    app.include_router(core_router)
    # /api/insights/ is served by two apps (it was apis/insights_urls.py).
    app.include_router(work_items_insights_router, prefix="/api/insights")
    app.include_router(feedback_insights_router, prefix="/api/insights")
    app.include_router(feedback_router, prefix="/api/feedback")
    app.include_router(work_items_router, prefix="/api/work-items")
    app.include_router(auth_router, prefix="/api/auth")
    app.include_router(integrations_router, prefix="/api/integrations")
    app.include_router(billing_router, prefix="/api/billing")


def create_app() -> FastAPI:
    docs_enabled = settings.DEBUG or settings.ENABLE_OPENAPI_SCHEMA
    app = FastAPI(
        title="Saramsa API",
        description="API documentation for Saramsa application",
        version="1.0.0",
        openapi_url="/api/schema/" if docs_enabled else None,
        docs_url="/api/docs/" if settings.DEBUG else None,
        redoc_url="/api/redoc/" if settings.DEBUG else None,
        redirect_slashes=False,  # Django ran with APPEND_SLASH = False
    )
    register_exception_handlers(app)
    _include_routers(app)
    use_django_route_matching(app)

    from apis.infrastructure.middleware import (
        AzureHostValidationMiddleware,
        RequestResponseLoggingMiddleware,
        SecurityHeadersMiddleware,
        SecurityLoggingMiddleware,
    )
    from apis.infrastructure.performance_middleware import (
        DatabaseQueryCountMiddleware,
        PerformanceTrackingMiddleware,
    )

    # Starlette runs the LAST added middleware first, so this list is added in
    # reverse of the old Django MIDDLEWARE order (CORS outermost).
    app.add_middleware(SecurityLoggingMiddleware)
    app.add_middleware(DatabaseQueryCountMiddleware)
    app.add_middleware(PerformanceTrackingMiddleware)
    app.add_middleware(RequestResponseLoggingMiddleware)
    if not settings.TESTING:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=[("*" + h if h.startswith(".") else h) for h in settings.ALLOWED_HOSTS] + ["*.azurewebsites.net"])
    app.add_middleware(
        SecurityHeadersMiddleware,
        ssl_redirect=settings.SECURE_SSL_REDIRECT,
        hsts_seconds=settings.SECURE_HSTS_SECONDS,
        production=not settings.DEBUG,
    )
    app.add_middleware(AzureHostValidationMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ALLOWED_ORIGINS,
        allow_origin_regex="|".join(settings.CORS_ALLOWED_ORIGIN_REGEXES) or None,
        allow_credentials=True,
        allow_methods=settings.CORS_ALLOW_METHODS,
        allow_headers=settings.CORS_ALLOW_HEADERS,
    )
    return app


def build_asgi_app():
    """Production entry point: telemetry first, then the instrumented app."""
    setup_observability()
    from apis.infrastructure.otel import instrument_asgi_app

    return instrument_asgi_app(create_app())


app = build_asgi_app()
