#!/usr/bin/env bash
# Post-deploy smoke test of the API.
#
#   scripts/ci/smoke.sh https://api-staging.example.com
#
# Always: liveness, deep readiness (database up; older releases ignore ?deep=1), an authenticated route refuses an anonymous call.
# With SMOKE_EMAIL and SMOKE_PASSWORD set (a dedicated smoke-test account, never a real user):
# log in, read /me and the workspace list. Read-only: it never creates or changes data.
set -euo pipefail

BASE="${1:?usage: smoke.sh <api base url>}"
BASE="${BASE%/}"
CURL=(curl --silent --show-error --max-time 30 --retry 3 --retry-delay 5 --retry-all-errors)

fail() { echo "::error title=Smoke test::$*"; exit 1; }

expect_status() {  # method path expected [curl args...]
  local method="$1" path="$2" expected="$3"; shift 3
  local status
  status=$("${CURL[@]}" -o /tmp/smoke-body -w '%{http_code}' -X "$method" "$@" "$BASE$path") || status=000
  if [ "$status" != "$expected" ]; then
    echo "--- response body (first 500 bytes) ---"; head -c 500 /tmp/smoke-body 2>/dev/null || true; echo
    fail "$method $path returned HTTP $status, expected $expected"
  fi
  echo "ok  $method $path -> $status"
}

expect_status GET /health/live 200
expect_status GET "/health/ready?deep=1" 200   # deep: always queries the database
jq -e '.database == "up"' /tmp/smoke-body > /dev/null || fail "/health/ready does not report the database up"
expect_status GET /api/v1/me 401

if [ -n "${SMOKE_EMAIL:-}" ] && [ -n "${SMOKE_PASSWORD:-}" ]; then
  body=$(jq -n --arg e "$SMOKE_EMAIL" --arg p "$SMOKE_PASSWORD" '{email: $e, password: $p}')
  expect_status POST /api/v1/auth/login 200 -H 'Content-Type: application/json' --data "$body"
  token=$(jq -r '.accessToken // empty' /tmp/smoke-body)
  [ -n "$token" ] || fail "login response has no accessToken"
  echo "::add-mask::$token"
  expect_status GET /api/v1/me 200 -H "Authorization: Bearer $token"
  expect_status GET /api/v1/workspaces 200 -H "Authorization: Bearer $token"
else
  echo "SMOKE_EMAIL/SMOKE_PASSWORD not set: skipping the signed-in checks."
fi
rm -f /tmp/smoke-body
echo "Smoke test passed for $BASE"
