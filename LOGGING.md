# Logging standard

How we log across the Saramsa backend (FastAPI API and Hatchet worker) and frontend (Next.js).
The goal: every log line is **professional, consistent, correlatable, and safe**.

## 1. Levels — strict semantics

| Level | Use for | Notes |
|---|---|---|
| `DEBUG` | Developer detail | Off in production. Never business-critical info. |
| `INFO` | Meaningful lifecycle events | Sparse. "Analysis started", "User registered". |
| `WARNING` | Handled / recoverable anomaly | A fallback was used, a retry happened, a soft limit hit. |
| `ERROR` | A real failure needing attention | **Always** `logger.exception(...)` (captures the traceback). |
| `CRITICAL` | System-level failure | Can't reach Postgres, etc. Rare. |

- Never emit `DEBUG`-grade detail at `INFO`.
- An `except` block that logs a failure uses `logger.exception("Failed to ...")`, not `logger.error(f"...: {e}")` (the latter drops the stack trace).
- Never `except: pass` in pipeline / auth / billing paths — at minimum log it.

## 2. Wording — neutral and factual

- **No emojis or icons. No exclamation marks. No hype words** ("successfully", "done!", "great").
- **Sentence case, no trailing period.** `Analysis completed`, not `analysis completed.`.
- **Event first; identifiers as structured fields** (`extra={}`), not interpolated prose.
- Consistent verbs per phase:

| Phase | Wording | Example |
|---|---|---|
| Start | `Starting <operation>` | `Starting feedback analysis` |
| Success | `<Subject> <past-tense verb>` | `Analysis completed`, `Email sent` |
| Skip / no-op | `Skipping <operation>: <reason>` | `Skipping re-delivered job: already complete` |
| Retry | `Retrying <operation> (attempt N)` | `Retrying LLM classification (attempt 2)` |
| Warning / fallback | `<condition>; <action taken>` | `Taxonomy regeneration failed; using cached taxonomy` |
| Failure | `Failed to <action>` (+ `logger.exception`) | `Failed to save analysis` |

### Examples

```python
# Good
logger.info("Analysis completed", extra={"analysis_id": aid, "duration_ms": ms})
logger.warning("Taxonomy regeneration failed; using cached taxonomy", extra={"project_id": pid})
try:
    save(...)
except Exception:
    logger.exception("Failed to save analysis", extra={"analysis_id": aid})

# Bad
logger.info(f"✅ Local ML pipeline completed in {t:.2f}s")     # emoji + prose + interpolation
logger.error(f"Error saving: {e}")                             # no traceback
logger.info(f"🔍 DEBUG: insight id {id}")                       # DEBUG-grade at INFO
```

## 3. Correlation + context

When telemetry is on (`app/infrastructure/observability`), log records are exported
through OpenTelemetry, so each one carries the active `trace_id` / `span_id`: a log
line written while handling a request or running a job links to that trace. Every
record also carries the resource attributes `service.name` (`OTEL_SERVICE_NAME`),
`service.instance.id` (host) and `deployment.environment` (`ENVIRONMENT`).

Pass identifiers as structured fields via `extra={}` (e.g. `project_id`, `run_id`,
`duration_ms`, `comment_count`), never interpolated into the message.

## 4. Never log

- Secrets / tokens / API keys / passwords.
- PII: emails, full user objects, request bodies.
- Full payloads / model output / comment **content** (log counts, not content).

## 5. Destinations

- Logs go to stdout **and**, when `APPLICATIONINSIGHTS_CONNECTION_STRING` is set, are exported via OpenTelemetry to
  **Azure Application Insights** (the durable, queryable store; container
  output is ephemeral on App Service). The API and the worker export to the same resource;
  give each its own `OTEL_SERVICE_NAME` (shown as `cloud_RoleName`).
- Per environment: use a **separate App Insights resource** (set the env's
  `APPLICATIONINSIGHTS_CONNECTION_STRING`), not one shared resource.

## 6. Frontend

- Use a small logger wrapper, not raw `console.*`; production builds strip debug
  logs. Never dump Redux state / payloads / PII to the browser console.
- Surface user-facing failures (toast/banner); don't swallow API errors silently.
- Client error tracking (e.g. Sentry) is the destination for uncaught errors —
  separate from this backend standard.
