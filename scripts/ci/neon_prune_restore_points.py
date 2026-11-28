#!/usr/bin/env python3
"""Delete old Neon restore-point branches, keeping the newest few.

    NEON_API_KEY=... NEON_PROJECT_ID=... [NEON_PARENT_BRANCH_ID=br-...] \\
      python3 scripts/ci/neon_prune_restore_points.py --keep 3 [--protect pre-v1.4.0] [--dry-run]

Run by the production deploy right after it created ``pre-<version>`` (``_deploy.yml``). The
Neon free plan allows 10 branches per project and keeps history for ~6 hours, so restore points
are the only way back to an older state and must not pile up.

Only branches whose name starts with ``pre-`` are candidates. Never deleted: the default branch,
the (legacy) primary branch, protected branches, ``NEON_PARENT_BRANCH_ID``, every branch not
named ``pre-*``, and the names given with ``--protect``. Candidates are ordered by
``created_at``; the newest ``--keep`` stay.

Errors never fail the deploy: a failed listing or deletion is reported as a GitHub warning and
the script exits 0 (the branch is simply left for the next run or the console). The API key is
never printed. Python standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any

API = os.environ.get("NEON_API_BASE", "https://console.neon.tech/api/v2")
PREFIX = "pre-"


def select_for_deletion(
    branches: list[dict[str, Any]],
    keep: int,
    protect: set[str] = frozenset(),  # type: ignore[assignment]
    parent_id: str | None = None,
) -> list[dict[str, Any]]:
    """The restore-point branches to delete: every ``pre-*`` branch but the newest ``keep``."""
    candidates = [
        b
        for b in branches
        if str(b.get("name", "")).startswith(PREFIX)
        and not b.get("default")
        and not b.get("primary")
        and not b.get("protected")
        and b.get("id") != parent_id
        and b.get("name") not in protect
    ]
    # ISO-8601 timestamps sort correctly as strings; a branch without one counts as newest
    # (kept), so an unexpected payload never causes a deletion.
    candidates.sort(key=lambda b: str(b.get("created_at") or "9999"), reverse=True)
    # Protected restore points (the one this deploy just created) count towards `keep`.
    protected_points = protect & {str(b.get("name")) for b in branches if str(b.get("name", "")).startswith(PREFIX)}
    remaining = max(keep - len(protected_points), 0)
    return candidates[remaining:]


def _request(method: str, path: str, key: str) -> tuple[int, Any]:
    req = urllib.request.Request(
        f"{API}{path}",
        method=method,
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 (fixed https host)
            body = resp.read()
            return resp.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as err:
        try:
            payload = json.loads(err.read() or b"{}")
        except ValueError:
            payload = {}
        return err.code, payload
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        return 0, {"message": str(getattr(err, "reason", err))}


def _warn(message: str) -> None:
    print(f"::warning title=Neon restore points::{message}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--keep", type=int, default=3, help="restore points to keep (default 3)")
    parser.add_argument("--protect", action="append", default=[], help="branch name never deleted")
    parser.add_argument("--dry-run", action="store_true", help="list what would be deleted")
    args = parser.parse_args(argv)
    if args.keep < 1:
        parser.error("--keep must be at least 1")

    key = os.environ.get("NEON_API_KEY", "")
    project = os.environ.get("NEON_PROJECT_ID", "")
    if not key or not project:
        _warn("NEON_API_KEY / NEON_PROJECT_ID not set; nothing pruned")
        return 0

    status, payload = _request("GET", f"/projects/{project}/branches", key)
    if status != 200 or not isinstance(payload.get("branches"), list):
        _warn(f"listing branches failed (HTTP {status}: {payload.get('message', '')}); nothing pruned")
        return 0

    doomed = select_for_deletion(
        payload["branches"], args.keep, set(args.protect), os.environ.get("NEON_PARENT_BRANCH_ID") or None
    )
    restore_points = [b for b in payload["branches"] if str(b.get("name", "")).startswith(PREFIX)]
    print(f"{len(restore_points)} restore point(s); keeping the newest {args.keep}, deleting {len(doomed)}")

    failed = 0
    for branch in doomed:
        label = f"{branch.get('name')} ({branch.get('id')}, created {branch.get('created_at')})"
        if args.dry_run:
            print(f"would delete {label}")
            continue
        for attempt in range(1, 4):
            status, body = _request("DELETE", f"/projects/{project}/branches/{branch['id']}", key)
            if status in (200, 202, 204, 404):  # 404: already gone
                print(f"deleted {label}")
                break
            if status in (0, 423, 429) or status >= 500:  # 423: another operation is running
                if attempt < 3:
                    time.sleep(5 * attempt)
                    continue
            _warn(f"could not delete {label}: HTTP {status} {body.get('message', '')}".rstrip())
            failed += 1
            break
    if failed:
        _warn(f"{failed} old restore point(s) left in place; delete them in the Neon console")
    return 0


if __name__ == "__main__":
    sys.exit(main())
