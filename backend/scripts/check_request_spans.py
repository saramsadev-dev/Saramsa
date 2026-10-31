#!/usr/bin/env python3
"""Does a request through the ASGI app produce a server span?

Server spans are what fill the AppRequests table in Application Insights, and
they are where request rate, error rate, and per-endpoint latency come from.
This answers whether they are being recorded, without needing Azure, a network,
or a deploy. Spans are collected in memory and counted.

    python scripts/check_request_spans.py

Expected: "server spans: 1".

Request spans come from the OpenTelemetry ASGI middleware that
``apis.infrastructure.otel.instrument_asgi_app`` wraps around the FastAPI app
in ``apis.main.build_asgi_app()``. An app object that skips that wrapper (e.g.
a server pointed at ``create_app()`` directly) records nothing. Use --simulate
to see either case in isolation:

    --simulate=wrapped   instrument_asgi_app(create_app())  -> 1 span
    --simulate=bare      create_app()                       -> 0 spans

With no --simulate flag, ``apis.main:app`` itself is imported (what gunicorn
serves), so the number reflects the real startup path rather than a
reconstruction of it.
"""
import argparse
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument(
    "--simulate",
    choices=["wrapped", "bare"],
    help="build the app inline (with or without the OTel wrapper) instead of importing apis.main:app",
)
parser.add_argument("--path", default="/api/auth/me/", help="URL path to request")
args = parser.parse_args()

# Local, self-contained settings (the old script used apis.settings_test).
# Nothing here connects to the database for an unauthenticated request.
for _key, _value in {
    "DEBUG": "True",
    "SARAMSA_TESTING": "True",
    "SECRET_KEY": "check-request-spans",
    "ALLOWED_HOSTS": "testserver,localhost",
    "DATABASE_URL": "postgresql://spans:spans@localhost:5432/spans",
    "DB_SSL_REQUIRE": "false",
    "ALLOW_IN_MEMORY_CACHE": "true",
}.items():
    os.environ.setdefault(_key, _value)
# setup_otel() returns early when there is no connection string, which would
# leave nothing instrumented locally. This makes it build a tracer provider so
# there is something to measure; no data leaves the machine.
os.environ.setdefault("OTEL_CONSOLE_EXPORTER", "true")

from fastapi.testclient import TestClient  # noqa: E402
from opentelemetry import trace  # noqa: E402
from opentelemetry.sdk.trace import TracerProvider  # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter  # noqa: E402

exporter = InMemorySpanExporter()
collector = SimpleSpanProcessor(exporter)

if args.simulate:
    from apis.infrastructure.otel import instrument_asgi_app
    from apis.main import create_app

    trace.set_tracer_provider(TracerProvider())
    trace.get_tracer_provider().add_span_processor(collector)

    application = create_app()
    if args.simulate == "wrapped":
        application = instrument_asgi_app(application)
    source = f"simulated ({args.simulate})"
else:
    # Importing the module runs it exactly as gunicorn does.
    from apis.main import app as application

    # Attach to the provider setup_otel() already installed, rather than
    # replacing it — set_tracer_provider only takes effect once.
    trace.get_tracer_provider().add_span_processor(collector)
    source = "apis.main:app"

with TestClient(application, raise_server_exceptions=False) as client:
    response = client.get(args.path)
server_spans = [s for s in exporter.get_finished_spans() if s.kind == trace.SpanKind.SERVER]

print()
print("=" * 62)
print(f"  source      : {source}")
print(f"  request     : GET {args.path}")
print(f"  HTTP status : {response.status_code}")
print(f"  server spans: {len(server_spans)}")
for s in server_spans:
    status_code = s.attributes.get("http.status_code", s.attributes.get("http.response.status_code"))
    print(f"     -> {s.name}  http.status_code={status_code}")
print("=" * 62)
if not server_spans:
    print("  0 spans. Requests are not being recorded.")
    print("  Compare:  --simulate=wrapped   vs   --simulate=bare")
print()
