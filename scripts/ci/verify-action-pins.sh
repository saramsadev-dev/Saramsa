#!/usr/bin/env bash
# Check that every action pinned to a commit SHA in .github/workflows matches the tag in its
# trailing comment (`uses: owner/repo@<sha> # vX.Y.Z`). Uses `git ls-remote` (no API token).
#
#   scripts/ci/verify-action-pins.sh
#
# Run it after editing a pin, and once before merging the pipeline: the pins were written from
# known release SHAs and should be confirmed against GitHub.
set -euo pipefail
cd "$(dirname "$0")/../.."

status=0
while read -r ref _ tag; do
  repo="${ref%@*}"; sha="${ref#*@}"
  repo=$(cut -d/ -f1-2 <<< "$repo")   # owner/repo (drop a sub-path such as /sub-action)
  refs=$(git ls-remote "https://github.com/$repo" "refs/tags/$tag" "refs/tags/$tag^{}")
  # An annotated tag lists the tag object and the peeled commit (^{}); the pin is the commit.
  actual=$(awk '/\^\{\}$/ {print $1; found=1} END {}' <<< "$refs")
  [ -n "$actual" ] || actual=$(awk 'NR==1 {print $1}' <<< "$refs")
  if [ "$actual" = "$sha" ]; then
    echo "ok       $repo $tag $sha"
  else
    echo "MISMATCH $repo $tag pinned $sha, tag points at ${actual:-<missing>}"
    status=1
  fi
done < <(grep -rhoE 'uses: *[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40} *# *v[0-9.]+' .github/workflows \
          | sed -E 's/uses: *//' | sort -u)
exit $status
