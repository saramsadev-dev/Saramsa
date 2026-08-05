"""Observability: correlation context, GenAI telemetry, and pipeline phases.

Everything the app uses to describe its own behaviour lives here rather than
being spread across ``apis/core/``, ``apis/infrastructure/``, and the
``LOGGING`` block in ``settings.py``. Three modules today:

  ``context``  contextvars (request/task/analysis/user/org) plus the
               ``CorrelationIdFilter`` that stamps them onto every LogRecord.
  ``genai``    ``log_token_usage`` — the single entry point every LLM call
               reports through (structured log + OTel span + OTel metrics).
  ``phases``   ``phase()`` / ``Heartbeat`` for pipeline step timings.

Import from the module, not from this package root — re-exporting here would
make ``import apis.observability`` pull in the OTel SDK on every Django
startup, including management commands that never emit telemetry.
"""
