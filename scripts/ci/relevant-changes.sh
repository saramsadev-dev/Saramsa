#!/usr/bin/env bash
# Decide whether a pull request touches files a job cares about (plain git, no third-party action).
#
#   scripts/ci/relevant-changes.sh '<ERE>' ['<ERE>' ...]
#
# Each argument is an extended regular expression matched against the changed paths (relative to
# the repository root). Markdown files (*.md) never count. Writes `run=true|false` to
# $GITHUB_OUTPUT (stdout when unset) and a line to the job summary.
#
# Only pull requests are filtered: any other event (push to master / staging, workflow_dispatch,
# workflow_call) always gives run=true. Used instead of workflow-level `paths:` filters because a
# required check whose workflow never starts blocks the merge, while a skipped job counts as passing.
#
# The pull_request checkout is GitHub's merge commit (fetch-depth: 2): its first parent is the base
# branch, so `HEAD^1 HEAD` is exactly what merging the PR changes. If that diff is unavailable the
# answer is run=true (never skip by accident).
set -euo pipefail

out() {
  if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "run=$1" >> "$GITHUB_OUTPUT"; else echo "run=$1"; fi
  [ -n "${GITHUB_STEP_SUMMARY:-}" ] && echo "$2" >> "$GITHUB_STEP_SUMMARY"
  echo "$2"
  exit 0
}

event="${EVENT_NAME:-${GITHUB_EVENT_NAME:-}}"
[ "$event" = "pull_request" ] || out true "Event '$event': always runs."
[ "$#" -gt 0 ] || out true "No path patterns given: runs."

if ! changed=$(git diff --name-only HEAD^1 HEAD 2>/dev/null); then
  out true "Could not diff the merge commit against its base: runs."
fi

relevant=$(grep -vE '\.md$' <<< "$changed" | grep -E "$(IFS='|'; echo "$*")" || true)
if [ -n "$relevant" ]; then
  echo "Relevant changes:"
  sed 's/^/  /' <<< "$relevant"
  out true "Relevant files changed ($(wc -l <<< "$relevant") of $(grep -c . <<< "$changed")): runs."
fi
out false "No relevant files changed ($(grep -c . <<< "$changed" || true) files in the PR): skipped."
