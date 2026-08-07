#!/usr/bin/env python3
"""Does a request through the WSGI app produce a server span?

Answers one question: when a request goes through Django, does OpenTelemetry
write a stopwatch record for it? Those records are what fill the AppRequests
table in Application Insights, and they are where request rate, error rate,
and per-endpoint latency come from.

Needs no Azure connection and no network. Spans are collected in memory and
printed, so this is safe to run locally as often as you like.

    python scripts/check_request_spans.py

Expected: "server spans: 1". If it prints 0, requests are not being recorded
in production either.

Background: OTel instruments Django by inserting a middleware at position 0 of
settings.MIDDLEWARE. Django's WSGIHandler.__init__ calls load_middleware(),
which snapshots that list into a fixed chain. Instrumenting AFTER the handler
is built therefore mutates a list nothing reads again -- no error, no spans.
Pass --order=fixed to see the same request instrumented in the correct order.
"""
import argparse
import io
import os
import sys
from pathlib import Path

# This script lives in backend/scripts/, so backend/ has to go on sys.path
# explicitly for `import apis` to resolve.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--order",
    choices=["current", "fixed"],
    default="current",
    help="'current' mirrors apis/wsgi.py as written; 'fixed' instruments first",
)
parser.add_argument(
    "--path", default="/api/auth/me/", help="URL path to request (default: %(default)s)"
)
args = parser.parse_args()

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apis.settings_test")

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

exporter = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(exporter))
trace.set_tracer_provider(provider)

from opentelemetry.instrumentation.django import DjangoInstrumentor
from django.core.wsgi import get_wsgi_application

if args.order == "fixed":
    DjangoInstrumentor().instrument()
    application = get_wsgi_application()
else:
    application = get_wsgi_application()
    DjangoInstrumentor().instrument()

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
print(f"  order       : {args.order}")
print(f"  request     : GET {args.path}")
print(f"  HTTP status : {status[0] if status else '?'}")
print(f"  server spans: {len(spans)}")
for s in spans:
    print(f"     -> {s.name}  http.status_code={s.attributes.get('http.status_code')}")
print("=" * 62)
if not spans:
    print("  0 spans. Requests are not being recorded.")
    print("  Compare with:  python scripts/check_request_spans.py --order=fixed")
print()
