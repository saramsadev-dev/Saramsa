"""Tests for neon_prune_restore_points.py.  Run: python -m pytest -q scripts/ci"""

from __future__ import annotations

import importlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import neon_prune_restore_points as prune  # noqa: E402


def branch(name, created, **extra):
    return {"id": f"br-{name}", "name": name, "created_at": created, **extra}


BRANCHES = [
    branch("main", "2026-01-01T00:00:00Z", default=True),
    branch("pre-v1.0.0", "2026-02-01T00:00:00Z"),
    branch("pre-v1.1.0", "2026-03-01T00:00:00Z"),
    branch("pre-v1.2.0", "2026-04-01T00:00:00Z"),
    branch("pre-v1.3.0", "2026-05-01T00:00:00Z"),
    branch("pre-v1.4.0", "2026-06-01T00:00:00Z"),
    branch("dev-alice", "2026-01-15T00:00:00Z"),
]


def names(branches):
    return sorted(b["name"] for b in branches)


def test_keeps_the_newest_three_restore_points():
    assert names(prune.select_for_deletion(BRANCHES, 3)) == ["pre-v1.0.0", "pre-v1.1.0"]


def test_never_touches_default_primary_protected_parent_or_other_branches():
    branches = [
        branch("pre-default", "2020-01-01T00:00:00Z", default=True),
        branch("pre-primary", "2020-01-01T00:00:00Z", primary=True),
        branch("pre-protected", "2020-01-01T00:00:00Z", protected=True),
        branch("pre-parent", "2020-01-01T00:00:00Z"),
        branch("production", "2020-01-01T00:00:00Z"),
        branch("staging", "2020-01-01T00:00:00Z"),
        branch("prev-x", "2020-01-01T00:00:00Z"),
    ]
    assert prune.select_for_deletion(branches, 1, parent_id="br-pre-parent") == []


def test_the_new_restore_point_counts_towards_keep_and_is_never_deleted():
    # The just-created branch has an odd timestamp; protecting it by name still keeps it.
    branches = BRANCHES + [branch("pre-v1.5.0-20260701", None)]
    doomed = prune.select_for_deletion(branches, 3, protect={"pre-v1.5.0-20260701"})
    assert names(doomed) == ["pre-v1.0.0", "pre-v1.1.0", "pre-v1.2.0"]


def test_nothing_to_delete_when_under_the_limit():
    assert prune.select_for_deletion(BRANCHES[:3], 3) == []


def test_missing_timestamps_are_kept():
    branches = [branch("pre-a", None), branch("pre-b", "2026-01-01T00:00:00Z"), branch("pre-c", "2026-02-01T00:00:00Z")]
    assert names(prune.select_for_deletion(branches, 2)) == ["pre-b"]


class _Neon(BaseHTTPRequestHandler):
    branches: list = []
    deleted: list = []
    fail_delete: dict = {}
    list_status = 200

    def log_message(self, *args):  # keep test output quiet
        pass

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        assert self.headers["Authorization"] == "Bearer test-key"
        if self.list_status != 200:
            return self._send(self.list_status, {"message": "boom"})
        self._send(200, {"branches": self.branches})

    def do_DELETE(self):
        branch_id = self.path.rsplit("/", 1)[-1]
        status = self.fail_delete.get(branch_id)
        if status:
            return self._send(status, {"message": "cannot delete"})
        type(self).deleted.append(branch_id)
        self._send(200, {"branch": {"id": branch_id}})


@pytest.fixture
def neon(monkeypatch):
    _Neon.branches = list(BRANCHES)
    _Neon.deleted = []
    _Neon.fail_delete = {}
    _Neon.list_status = 200
    server = HTTPServer(("127.0.0.1", 0), _Neon)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("NEON_API_BASE", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("NEON_API_KEY", "test-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "proj-1")
    monkeypatch.delenv("NEON_PARENT_BRANCH_ID", raising=False)
    monkeypatch.setattr(prune.time, "sleep", lambda _s: None)
    importlib.reload(prune)
    monkeypatch.setattr(prune.time, "sleep", lambda _s: None)
    yield _Neon
    server.shutdown()


def test_deletes_old_restore_points(neon, capsys):
    assert prune.main(["--keep", "3", "--protect", "pre-v1.4.0"]) == 0
    assert sorted(neon.deleted) == ["br-pre-v1.0.0", "br-pre-v1.1.0"]
    assert "test-key" not in capsys.readouterr().out


def test_dry_run_deletes_nothing(neon):
    assert prune.main(["--keep", "1", "--dry-run"]) == 0
    assert neon.deleted == []


def test_a_failed_deletion_is_a_warning_not_a_failure(neon, capsys):
    neon.fail_delete = {"br-pre-v1.0.0": 400}
    assert prune.main(["--keep", "3"]) == 0
    assert neon.deleted == ["br-pre-v1.1.0"]
    assert "::warning" in capsys.readouterr().out


def test_a_failed_listing_is_a_warning_not_a_failure(neon, capsys):
    neon.list_status = 500
    assert prune.main(["--keep", "3"]) == 0
    assert neon.deleted == []
    assert "listing branches failed" in capsys.readouterr().out


def test_unreachable_api_is_a_warning(monkeypatch, capsys):
    monkeypatch.setenv("NEON_API_BASE", "http://127.0.0.1:9")
    monkeypatch.setenv("NEON_API_KEY", "k")
    monkeypatch.setenv("NEON_PROJECT_ID", "p")
    importlib.reload(prune)
    assert prune.main([]) == 0
    assert "::warning" in capsys.readouterr().out


def test_without_credentials_nothing_happens(monkeypatch, capsys):
    monkeypatch.delenv("NEON_API_KEY", raising=False)
    assert prune.main([]) == 0
    assert "nothing pruned" in capsys.readouterr().out
