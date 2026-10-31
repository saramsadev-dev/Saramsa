#!/bin/bash
set -e

echo "Starting Saramsa API..."
echo "Current directory: $(pwd)"
echo "Contents: $(ls -la | head -10)"

# Oryx sets the correct working directory, no need to cd
# The application is extracted to /tmp/... by Oryx, not /home/site/wwwroot

# Verify apis module exists
if [ -d "apis" ]; then
    echo "✓ apis directory found"
else
    echo "✗ ERROR: apis directory not found!"
    echo "Looking in: $(pwd)"
    echo "Files available:"
    ls -la
    exit 1
fi

# Apply database migrations (Alembic) BEFORE gunicorn binds the port. Azure
# App Service is configured with `appCommandLine: "bash startup.sh"`, which
# overrides the Dockerfile.api CMD — so a migrate step in CMD alone never runs
# in prod. Running it here keeps every deploy self-contained: if the migration
# fails, gunicorn never starts, the health probe fails, and Azure rolls back to
# the previous container. migrate-safe holds a PostgreSQL advisory lock (same
# lock id as the old Django migrate_safe) so concurrent instances serialise.
echo "Applying migrations with advisory lock protection..."
python -m apis.cli feedback-analysis migrate-safe

# Best-effort: shorten Linux TCP retransmit so a vanished Redis (ungraceful close)
# is detected in ~1 min instead of ~13-15 min. Azure Cache for Redis recommends this.
# Non-privileged hosts (e.g. App Service) may reject it — fine, the client-side socket
# timeouts already bound the hang to seconds.
sysctl -w net.ipv4.tcp_retries2=5 2>/dev/null || echo "note: could not set tcp_retries2 (non-privileged host); client socket timeouts still apply"

# Start Gunicorn with Uvicorn (ASGI) workers.
#
# Workers: the Django deployment ran 2 gthread workers x 8 threads (16
# concurrent requests). Threads don't apply to UvicornWorker: each worker is
# one event loop, and our synchronous route handlers run in its thread pool
# (40 threads by default), so 2 workers already serve more concurrent requests
# than before while keeping the same memory footprint (one app copy per
# worker). Override with GUNICORN_WORKERS when the App Service plan has more
# cores/RAM; (2 x cores) + 1 is the usual ceiling.
#
# --timeout 600 is kept (gunicorn kills a worker whose event loop stops
# heart-beating for that long). --forwarded-allow-ips="*" trusts Azure's front
# end for X-Forwarded-Proto/For, as Django did via SECURE_PROXY_SSL_HEADER, so
# absolute URLs (OAuth redirect URIs) are built with https.
echo "Starting Gunicorn (Uvicorn workers) from: $(pwd)"
exec gunicorn apis.main:app \
    -k uvicorn.workers.UvicornWorker \
    --bind=0.0.0.0:8000 \
    --workers "${GUNICORN_WORKERS:-2}" \
    --timeout 600 \
    --forwarded-allow-ips="*" \
    --access-logfile - --error-logfile - --log-level info
