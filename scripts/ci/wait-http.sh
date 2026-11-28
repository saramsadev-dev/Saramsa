#!/usr/bin/env bash
# Poll a URL until it answers HTTP 200.
#
#   scripts/ci/wait-http.sh <url> [attempts=20] [delay_seconds=15]
#
# A curl timeout or connection error counts as status 000 and is retried (a scaled-to-zero
# staging API can take a while to cold-start).
set -euo pipefail

URL="${1:?usage: wait-http.sh <url> [attempts] [delay]}"
ATTEMPTS="${2:-20}"
DELAY="${3:-15}"

status=000
for i in $(seq 1 "$ATTEMPTS"); do
  status=$(curl --silent --output /dev/null --write-out '%{http_code}' --max-time 30 "$URL") || status=000
  echo "Attempt $i/$ATTEMPTS: $URL -> HTTP $status"
  if [ "$status" = "200" ]; then
    exit 0
  fi
  if [ "$i" -lt "$ATTEMPTS" ]; then
    sleep "$DELAY"
  fi
done
echo "::error title=Health check::$URL did not return HTTP 200 after $ATTEMPTS attempts (last: $status)"
exit 1
