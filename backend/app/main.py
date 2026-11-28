"""API entry point.

    uvicorn app.main:app --reload                       (local)
    gunicorn app.main:app -k uvicorn.workers.UvicornWorker   (production)
"""

from __future__ import annotations

import importlib

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core import health
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging_setup import configure_logging
from app.core.request_context import RequestContextMiddleware
from app.features import JOB_MODULES, ROUTER_MODULES
from app.features.audit import AuditMiddleware
from app.infrastructure.observability import instrument_app, setup_observability

API_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)
    telemetry = settings.environment != "test" and setup_observability(settings)
    docs = settings.environment != "production"
    app = FastAPI(
        title="Saramsa API",
        version="1.0.0",
        openapi_url=f"{API_PREFIX}/openapi.json" if docs else None,
        docs_url=f"{API_PREFIX}/docs" if docs else None,
        redoc_url=None,
    )
    register_error_handlers(app)

    for module in JOB_MODULES:
        importlib.import_module(module)

    app.include_router(health.router)
    api = APIRouter(prefix=API_PREFIX)
    api.include_router(health.router)
    for module in ROUTER_MODULES:
        api.include_router(importlib.import_module(module).router)
    app.include_router(api)

    # Starlette runs the last-added middleware first: request context, then CORS, then audit.
    app.add_middleware(AuditMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestContextMiddleware)
    if telemetry:
        instrument_app(app, settings)
    return app


app = create_app()
