#!/usr/bin/env python3
"""Does a request through the WSGI app produce a server span?

Server spans are what fill the AppRequests table in Application Insights, and
they are where request rate, error rate, and per-endpoint latency come from.
This answers whether they are being recorded, without needing Azure, a network,
or a deploy. Spans are collected in memory and counted.

    python scripts/check_request_spans.py

Expected: "server spans: 1".

Startup order decides this. OTel records request spans via a middleware it
inserts at settings.MIDDLEWARE[0], and Django's WSGIHandler.__init__ snapshots
that list into a fixed chain. Instrumentation therefore has to happen before
the handler is constructed. Use --simulate to see either order in isolation:

    --simulate=before   instrument, then build   -> 1 span
    --simulate=after    build, then instrument   -> 0 spans

With no --simulate flag, apis/wsgi.py itself is imported, so the number
reflects the real startup path rather than a reconstruction of it.
"""
import argparse
import io
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--simulate",
    choices=["before", "after"],
    help="build the app inline in the given order instead of importing apis/wsgi.py",
)
parser.add_argument("--path", default="/api/auth/me/", help="URL path to request")
args = parser.parse_args()

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apis.settings_test")
# setup_otel() returns early when there is no connection string, which would
# leave nothing instrumented locally. This makes it build a tracer provider so
# there is something to measure; no data leaves the machine.
os.environ.setdefault("OTEL_CONSOLE_EXPORTER", "true")

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

exporter = InMemorySpanExporter()
collector = SimpleSpanProcessor(exporter)

if args.simulate:
    from django.core.wsgi import get_wsgi_application
    from opentelemetry.instrumentation.django import DjangoInstrumentor

    trace.set_tracer_provider(TracerProvider())
    trace.get_tracer_provider().add_span_processor(collector)

    if args.simulate == "before":
        DjangoInstrumentor().instrument()
        application = get_wsgi_application()
    else:
        application = get_wsgi_application()
        DjangoInstrumentor().instrument()
    source = f"simulated ({args.simulate})"
else:
    # Importing the module runs it exactly as gunicorn does.
    from apis.wsgi import application

    # Attach to the provider setup_otel() already installed, rather than
    # replacing it — set_tracer_provider only takes effect once.
    trace.get_tracer_provider().add_span_processor(collector)
    source = "apis/wsgi.py"

environ = {
    "REQUEST_METHOD": "GET",
    "PATH_INFO": args.path,
    "SERVER_NAME": "testserver",
    "SERVER_PORT": "80",
    "SERVER_PROTOCOL": "HTTP/1.1",
    "wsgi.input": io.BytesIO(b""),
    "wsgi.errors": sys.stderr,
    "wsgi.url_scheme": "http",
}

status = []
list(application(environ, lambda s, _h: status.append(s)))
spans = exporter.get_finished_spans()

print()
print("=" * 62)
print(f"  source      : {source}")
print(f"  request     : GET {args.path}")
print(f"  HTTP status : {status[0] if status else '?'}")
print(f"  server spans: {len(spans)}")
for s in spans:
    print(f"     -> {s.name}  http.status_code={s.attributes.get('http.status_code')}")
print("=" * 62)
if not spans:
    print("  0 spans. Requests are not being recorded.")
    print("  Compare:  --simulate=before   vs   --simulate=after")
print()
