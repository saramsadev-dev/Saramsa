#!/usr/bin/env bash
# Create a Neon branch as a restore point of the production database, right before migrating.
#
#   NEON_API_KEY=... NEON_PROJECT_ID=... [NEON_PARENT_BRANCH_ID=br-...] \
#     scripts/ci/neon-restore-point.sh pre-v1.2.3
#
# A Neon branch is a copy-on-write snapshot of its parent at this instant (no compute is
# attached, so it costs storage only for pages that later diverge). Without
# NEON_PARENT_BRANCH_ID the project's default branch is the parent. If the name exists already
# (a re-run of the same release) a suffix is added. Prints the branch id and name; writes
# `branch_id` and `branch_name` to $GITHUB_OUTPUT when set. The API key is never echoed.
#
# _deploy.yml then runs neon_prune_restore_points.py (keep the newest 3 pre-* branches; the
# Neon free plan allows 10 branches per project).
#
# Recovery from this branch is manual and a last resort: docs/deployment.md, "Neon restore".
set -euo pipefail

NAME="${1:?usage: neon-restore-point.sh <branch name>}"
: "${NEON_API_KEY:?NEON_API_KEY is not set}"
: "${NEON_PROJECT_ID:?NEON_PROJECT_ID is not set}"
API="https://console.neon.tech/api/v2/projects/${NEON_PROJECT_ID}/branches"

create() {
  local name="$1" body
  if [ -n "${NEON_PARENT_BRANCH_ID:-}" ]; then
    body=$(jq -n --arg n "$name" --arg p "$NEON_PARENT_BRANCH_ID" '{branch: {name: $n, parent_id: $p}}')
  else
    body=$(jq -n --arg n "$name" '{branch: {name: $n}}')
  fi
  curl --silent --show-error --max-time 60 -o /tmp/neon-branch.json -w '%{http_code}' \
    -X POST "$API" \
    -H "Authorization: Bearer ${NEON_API_KEY}" \
    -H 'Accept: application/json' -H 'Content-Type: application/json' \
    --data "$body"
}

branch="$NAME"
for attempt in 1 2 3 4 5; do
  status=$(create "$branch") || status=000
  case "$status" in
    200|201) break ;;
    409) branch="${NAME}-$(date -u +%Y%m%d%H%M%S)"; echo "Branch exists; retrying as $branch" ;;
    423|429|5*) echo "Neon answered $status; retrying in 10s"; sleep 10 ;;
    *) echo "::error title=Neon restore point::creating branch $branch failed with HTTP $status: $(jq -r '.message // empty' /tmp/neon-branch.json 2>/dev/null)"
       exit 1 ;;
  esac
  if [ "$attempt" = 5 ]; then
    echo "::error title=Neon restore point::giving up after $attempt attempts (last HTTP $status)"; exit 1
  fi
done

id=$(jq -r '.branch.id' /tmp/neon-branch.json)
rm -f /tmp/neon-branch.json
echo "Created Neon restore point $branch ($id)"
if [ -n "${GITHUB_OUTPUT:-}" ]; then
  { echo "branch_id=$id"; echo "branch_name=$branch"; } >> "$GITHUB_OUTPUT"
fi
