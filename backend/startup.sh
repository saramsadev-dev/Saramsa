#!/bin/bash
# Start the Saramsa API: apply migrations, then serve app.main:app.
# Used as the Docker CMD (Dockerfile.api) and by App Service (appCommandLine).
set -e

cd "$(dirname "$0")"

# Migrations run BEFORE gunicorn binds the port: if they fail, the container never
# answers the health probe and Azure keeps the previous container serving.
# app.cli migrate holds a PostgreSQL advisory lock, so instances starting together
# take turns; on an up-to-date database it is a quick no-op.
echo "Applying database migrations..."
python -m app.cli migrate

# Gunicorn manages uvicorn (ASGI) workers. Each worker is one event loop; synchronous
# route handlers run in its thread pool, so a few workers serve many concurrent
# requests. GUNICORN_WORKERS overrides the count ((2 x cores) + 1 is the usual ceiling).
#
# --timeout: for uvicorn workers this only fires when a worker's event loop stops
# heart-beating (a blocked loop), not on slow requests; long work runs in Hatchet jobs.
# --forwarded-allow-ips="*": trust Azure's front end for X-Forwarded-Proto/For so
# absolute URLs (OAuth redirect URIs) are built with https.
echo "Starting gunicorn (uvicorn workers)..."
exec gunicorn app.main:app \
    -k uvicorn.workers.UvicornWorker \
    --bind=0.0.0.0:8000 \
    --workers "${GUNICORN_WORKERS:-2}" \
    --timeout "${GUNICORN_TIMEOUT:-120}" \
    --graceful-timeout 30 \
    --forwarded-allow-ips="*" \
    --access-logfile - --error-logfile - --log-level info
