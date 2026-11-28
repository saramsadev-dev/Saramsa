"""Role checks on every mutating scoped route, enumerated from ``app.routes`` (see ``tenants.py``).

Inside one workspace: project viewers may change nothing, editors nothing reserved for project
admins, and workspace-level changes need the role written next to each route below. The sets are
explicit so a new mutating route must be placed in them (the enumeration test fails otherwise).
"""

from __future__ import annotations

import httpx
import pytest

from app.infrastructure.tests.conftest import _reset_llm_state  # noqa: F401
from app.tests.tenants import ROUTES, add_member, add_project_member, build_world, call, make_user


@pytest.fixture
def world(client, monkeypatch):
    world = build_world(client, monkeypatch)
    # From here on, a provider call a role is allowed to make meets an outage (a 502), not an
    # unscripted-request error: these tests only care whether the role check let it through.
    from app.features.integrations.providers import _http

    def handler(request):
        try:
            return world.fake_http.handler(request)
        except AssertionError:
            return httpx.Response(503, json={"error": "down"})

    monkeypatch.setattr(_http, "transport", httpx.MockTransport(handler))
    return world


def test_the_isolation_fingerprint_sees_any_change_to_workspace_a(world):
    """test_workspace_isolation.py relies on this digest to prove an attack changed nothing."""
    from app.features.identity.tests.fixtures import auth_headers

    before = world.a_fingerprint()
    url = f"/api/v1/projects/{world.ids['project_id']}/work-items/{world.ids['work_item_id']}"
    assert world.client.patch(url, headers=auth_headers(world.owner_a), json={"title": "Edited"}).status_code == 200
    after = world.a_fingerprint()

    assert [t for t in before if before[t] != after[t]] == ["work_items"]


def _project_user(world, role: str):
    user = make_user()
    add_member(world.ids["workspace_id"], user, "member")
    add_project_member(world.ids["project_id"], world.ids["workspace_id"], user, role)
    return user


def _desc(route, who, resp) -> str:
    return f"{route} as {who}: {resp.status_code} {resp.text[:300]}"


PROJECT_MUTATING = [r for r in ROUTES if "{project_id}" in r.path and r.mutating]

#: Mutating project routes a project viewer may call: they change nothing of the project's.
VIEWER_MAY = {
    "PUT /api/v1/projects/{project_id}/last-viewed",  # the viewer's own "last viewed" marker
    "POST /api/v1/projects/{project_id}/work-items/quality-check",  # a read-only check
}
#: Mutating project routes an editor may not call: project settings and membership.
ADMIN_ONLY = {
    "PATCH /api/v1/projects/{project_id}",
    "DELETE /api/v1/projects/{project_id}",
    "PUT /api/v1/projects/{project_id}/members/{user_id}",
    "DELETE /api/v1/projects/{project_id}/members/{user_id}",
    "PUT /api/v1/projects/{project_id}/work-item-quality-rules",
}


@pytest.mark.parametrize("route", PROJECT_MUTATING, ids=str)
def test_project_viewers_change_nothing_and_editors_no_settings_or_members(world, route):
    # The viewer goes first: a refused call changes nothing, so the editor then meets the same data.
    viewer, editor = _project_user(world, "viewer"), _project_user(world, "editor")

    resp = call(world, route, viewer, world.ids, world.ids["workspace_id"])
    if str(route) in VIEWER_MAY:
        assert resp.status_code != 403, _desc(route, "viewer", resp)
    else:
        assert resp.status_code == 403, _desc(route, "viewer", resp)

    resp = call(world, route, editor, world.ids, world.ids["workspace_id"])
    if str(route) in ADMIN_ONLY:
        assert resp.status_code == 403, _desc(route, "editor", resp)
    else:
        assert resp.status_code != 403, _desc(route, "editor", resp)
    assert resp.status_code < 500 or resp.status_code in (502, 503), _desc(route, "editor", resp)


WORKSPACE_MUTATING = [r for r in ROUTES if "{project_id}" not in r.path and r.mutating]
WORKSPACE_ROLES = ["viewer", "member", "admin", "owner"]

#: Workspace-level changes, by the lowest workspace role that may make them.
WORKSPACE_MINIMUM = {
    "PATCH /api/v1/workspaces/{workspace_id}": "admin",
    "DELETE /api/v1/workspaces/{workspace_id}": "owner",
    "PUT /api/v1/workspaces/{workspace_id}/default": "viewer",  # the caller's own default
    "POST /api/v1/workspaces/{workspace_id}/transfer-ownership": "owner",
    "PATCH /api/v1/workspaces/{workspace_id}/members/{user_id}": "admin",
    "DELETE /api/v1/workspaces/{workspace_id}/members/{user_id}": "admin",
    "POST /api/v1/workspaces/{workspace_id}/invites": "admin",
    "DELETE /api/v1/workspaces/{workspace_id}/invites/{invite_id}": "admin",
    "POST /api/v1/projects": "member",
    "POST /api/v1/integrations": "admin",
    "DELETE /api/v1/integrations/{account_id}": "admin",
    "POST /api/v1/integrations/{account_id}/test": "admin",
    "POST /api/v1/integrations/asana-workspaces": "admin",
    "POST /api/v1/billing/checkout-sessions": "admin",
    "POST /api/v1/billing/portal-sessions": "admin",
    "POST /api/v1/billing/subscription/cancel": "admin",
    "POST /api/v1/billing/subscription/resume": "admin",
}


def test_every_mutating_route_has_a_stated_role():
    assert sorted(str(r) for r in WORKSPACE_MUTATING) == sorted(WORKSPACE_MINIMUM)
    assert VIEWER_MAY | ADMIN_ONLY <= {str(r) for r in PROJECT_MUTATING}


@pytest.mark.parametrize("route", WORKSPACE_MUTATING, ids=str)
def test_workspace_changes_need_the_stated_role(world, route):
    minimum = WORKSPACE_ROLES.index(WORKSPACE_MINIMUM[str(route)])
    # Lowest role first: refused calls change nothing; the first allowed one may (and ends the test).
    for role in WORKSPACE_ROLES[:3]:
        user = make_user()
        add_member(world.ids["workspace_id"], user, role)

        resp = call(world, route, user, world.ids, world.ids["workspace_id"])

        if WORKSPACE_ROLES.index(role) >= minimum:
            assert resp.status_code != 403, _desc(route, role, resp)
            return
        assert resp.status_code == 403, _desc(route, role, resp)
