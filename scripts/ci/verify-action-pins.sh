#!/usr/bin/env bash
# Check the `uses:` references of every workflow (.github/workflows/*.yml|*.yaml) and local
# composite action (.github/actions/**/action.yml|yaml):
#
#   1. every third-party action is pinned to a full commit SHA with its tag as a trailing comment
#      (`uses: owner/repo@<40-hex sha> # vX.Y.Z`), unless it is listed in UNPINNED_TODO below;
#   2. (online) each pinned SHA is the commit its tag points at, via `git ls-remote` (no API token).
#
#   scripts/ci/verify-action-pins.sh             # both checks
#   scripts/ci/verify-action-pins.sh --offline   # check 1 only (no network)
#
# Local actions (`./...`) and `docker://` references are not checked.
# Run it after editing a pin, and once before merging the pipeline: the pins were written from
# known release SHAs and should be confirmed against GitHub.
set -euo pipefail
cd "$(dirname "$0")/../.."

# Actions that have no SHA pin yet ("owner/repo@ref"). Every entry is a TODO: pin it (and the
# matching entry in docs/deployment.md -> Security) and remove it from this list.
UNPINNED_TODO=(
)

offline=false
[ "${1:-}" = "--offline" ] && offline=true

mapfile -t files < <(find .github/workflows .github/actions \
  \( -name '*.yml' -o -name '*.yaml' \) -type f 2>/dev/null | sort)
[ "${#files[@]}" -gt 0 ] || { echo "no workflow files found" >&2; exit 1; }

status=0

# 1. Pinning. `uses:` may be a list item (`- uses:`) and the value may be quoted.
while IFS=: read -r file line text; do
  ref=$(sed -E "s/^[[:space:]-]*uses:[[:space:]]*['\"]?([^'\" #]+).*/\1/" <<< "$text")
  case "$ref" in ./*|docker://*) continue ;; esac
  if [[ "$text" =~ @[0-9a-f]{40}[\'\"]?[[:space:]]+#[[:space:]]*v[0-9][0-9.]* ]]; then
    continue
  fi
  todo=false
  for t in "${UNPINNED_TODO[@]+"${UNPINNED_TODO[@]}"}"; do [ "$t" = "$ref" ] && todo=true; done
  if $todo; then
    echo "todo     $file:$line $ref (listed in UNPINNED_TODO)"
  else
    echo "UNPINNED $file:$line $ref (pin to a commit SHA with '# vX.Y.Z', or add to UNPINNED_TODO)"
    status=1
  fi
done < <(grep -nH -E '^[[:space:]-]*uses:' "${files[@]}")

$offline && { [ $status -eq 0 ] && echo "all actions pinned (offline check)"; exit $status; }

# 2. Each pinned SHA matches its tag.
while read -r ref _ tag; do
  repo="${ref%@*}"; sha="${ref#*@}"
  repo=$(cut -d/ -f1-2 <<< "$repo")   # owner/repo (drop a sub-path such as /sub-action)
  refs=$(git ls-remote "https://github.com/$repo" "refs/tags/$tag" "refs/tags/$tag^{}")
  # An annotated tag lists the tag object and the peeled commit (^{}); the pin is the commit.
  actual=$(awk '/\^\{\}$/ {print $1}' <<< "$refs")
  [ -n "$actual" ] || actual=$(awk 'NR==1 {print $1}' <<< "$refs")
  if [ "$actual" = "$sha" ]; then
    echo "ok       $repo $tag $sha"
  else
    echo "MISMATCH $repo $tag pinned $sha, tag points at ${actual:-<missing>}"
    status=1
  fi
done < <(grep -hoE "uses: *['\"]?[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}['\"]? *# *v[0-9.]+" "${files[@]}" \
          | sed -E "s/uses: *//; s/['\"]//g" | sort -u)
exit $status
