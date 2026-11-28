"""The audit trail: every request that changes something leaves one ``audit_events`` row."""

from __future__ import annotations

from sqlalchemy import select

from app.core.db import session_scope
from app.features.audit.models import AuditEvent
from app.features.identity.tests.fixtures import auth_headers


def _events(project_id) -> list[AuditEvent]:
    with session_scope() as session:
        rows = session.scalars(select(AuditEvent).where(AuditEvent.project_id == project_id)).all()
        session.expunge_all()
        return list(rows)


def test_a_change_is_recorded_with_who_where_and_the_request_id(client, make_user, make_workspace, make_project):
    owner = make_user()
    workspace = make_workspace(owner)
    project = make_project(workspace.id, owner)

    resp = client.patch(
        f"/api/v1/projects/{project.id}",
        headers={**auth_headers(owner), "X-Request-ID": "req-abc-123"},
        json={"description": "secret plans"},
    )

    assert resp.status_code == 200, resp.text
    assert resp.headers["X-Request-ID"] == "req-abc-123"
    [event] = _events(project.id)
    assert event.action == "PATCH /api/v1/projects/{project_id}"
    assert event.actor_user_id == owner.id
    assert event.workspace_id == workspace.id
    assert event.target_ids == {"project_id": str(project.id)}
    assert (event.status_code, event.outcome, event.request_id) == (200, "success", "req-abc-123")
    # The request body is never stored.
    assert "secret" not in repr(vars(event))


def test_a_refused_change_is_recorded_as_denied(client, make_user, make_workspace, make_project):
    owner, stranger = make_user(), make_user()
    project = make_project(make_workspace(owner).id, owner)

    resp = client.patch(f"/api/v1/projects/{project.id}", headers=auth_headers(stranger), json={"name": "x"})

    assert resp.status_code in (403, 404)
    [event] = _events(project.id)
    assert event.actor_user_id == stranger.id
    assert event.outcome == ("denied" if resp.status_code == 403 else "rejected")


def test_reads_are_not_recorded_and_every_response_has_a_request_id(client, make_user, make_workspace, make_project):
    owner = make_user()
    project = make_project(make_workspace(owner).id, owner)

    resp = client.get(f"/api/v1/projects/{project.id}", headers=auth_headers(owner))

    assert resp.status_code == 200
    assert len(resp.headers["X-Request-ID"]) == 32  # generated when the caller sends none
    assert _events(project.id) == []


def test_an_unsafe_request_id_is_replaced(client):
    resp = client.get("/health", headers={"X-Request-ID": "bad id\nwith newline"})

    assert resp.headers["X-Request-ID"] != "bad id\nwith newline"
    assert len(resp.headers["X-Request-ID"]) == 32
