"""Projects in a workspace: create, list (recently viewed first), read, update, delete."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.features.identity.tests.fixtures import auth_headers
from app.features.projects.models import Project, ProjectMember, ProjectView
from app.features.workspaces.tests.fixtures import workspace_headers

JIRA_LINK = {"provider": "jira", "externalId": "10001", "externalKey": "ACME", "url": "https://acme.atlassian.net"}


def _project_roles(db, project_id) -> dict[uuid.UUID, str]:
    rows = db.scalars(select(ProjectMember).where(ProjectMember.project_id == project_id))
    return {m.user_id: m.role for m in rows}


# --- Create -----------------------------------------------------------------------


def test_a_member_creates_a_project_and_owns_it(client, make_user, make_workspace, add_member, db):
    owner, member = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, member, "member")

    resp = client.post(
        "/api/v1/projects",
        headers=workspace_headers(member, ws.id),
        json={"name": "  Mobile app  ", "description": "iOS + Android", "externalLinks": [JIRA_LINK]},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Mobile app"
    assert body["description"] == "iOS + Android"
    assert body["workspaceId"] == str(ws.id)
    assert body["status"] == "active"
    assert body["role"] == "owner"
    assert body["lastViewedAt"] is None
    assert body["canDelete"] is True
    assert body["externalLinks"] == [{**JIRA_LINK, "integrationAccountId": None}]
    project = db.get(Project, uuid.UUID(body["id"]))
    assert project.workspace_id == ws.id
    assert project.created_by_id == member.id
    assert _project_roles(db, project.id) == {member.id: "owner"}


def test_workspace_viewers_cannot_create_projects(client, make_user, make_workspace, add_member, db):
    ws = make_workspace(make_user())
    viewer = make_user()
    add_member(ws.id, viewer, "viewer")

    resp = client.post("/api/v1/projects", headers=workspace_headers(viewer, ws.id), json={"name": "X"})

    assert resp.status_code == 403
    assert db.scalars(select(Project)).first() is None


def test_non_members_cannot_create_or_list_projects_in_a_workspace(client, make_user, make_workspace):
    ws = make_workspace(make_user())
    outsider = make_user()
    headers = workspace_headers(outsider, ws.id)

    assert client.post("/api/v1/projects", headers=headers, json={"name": "X"}).status_code == 403
    assert client.get("/api/v1/projects", headers=headers).status_code == 403


def test_project_name_is_required(client, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)

    resp = client.post("/api/v1/projects", headers=workspace_headers(owner, ws.id), json={"name": "   "})

    assert resp.status_code == 422


def test_an_external_project_can_be_linked_only_once_per_workspace(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner)
    headers = workspace_headers(owner, ws.id)
    assert client.post("/api/v1/projects", headers=headers, json={"name": "A", "externalLinks": [JIRA_LINK]}).status_code == 201

    resp = client.post("/api/v1/projects", headers=headers, json={"name": "B", "externalLinks": [JIRA_LINK]})

    assert resp.status_code == 409
    assert '"A"' in resp.json()["error"]["message"]
    other_ws = make_workspace(owner, "Other")
    resp = client.post(
        "/api/v1/projects", headers=workspace_headers(owner, other_ws.id), json={"name": "C", "externalLinks": [JIRA_LINK]}
    )
    assert resp.status_code == 201


# --- List -------------------------------------------------------------------------


def test_list_puts_recently_viewed_first_then_newest(client, make_user, make_workspace, make_project):
    owner = make_user()
    ws = make_workspace(owner)
    old = make_project(ws.id, owner, "Old")
    middle = make_project(ws.id, owner, "Middle")
    new = make_project(ws.id, owner, "New")
    headers = workspace_headers(owner, ws.id)

    names = [p["name"] for p in client.get("/api/v1/projects", headers=headers).json()["items"]]
    assert names == ["New", "Middle", "Old"]

    assert client.put(f"/api/v1/projects/{old.id}/last-viewed", headers=auth_headers(owner)).status_code == 204
    assert client.put(f"/api/v1/projects/{middle.id}/last-viewed", headers=auth_headers(owner)).status_code == 204

    page = client.get("/api/v1/projects", headers=headers).json()
    assert page["total"] == 3
    assert [p["name"] for p in page["items"]] == ["Middle", "Old", "New"]
    assert page["items"][0]["lastViewedAt"] is not None
    assert page["items"][2]["id"] == str(new.id)
    assert page["items"][2]["lastViewedAt"] is None


def test_list_pages_with_limit_and_offset_in_last_viewed_order(client, make_user, make_workspace, make_project):
    owner = make_user()
    ws = make_workspace(owner)
    projects = [make_project(ws.id, owner, f"P{i}") for i in range(5)]
    client.put(f"/api/v1/projects/{projects[0].id}/last-viewed", headers=auth_headers(owner))
    headers = workspace_headers(owner, ws.id)

    first = client.get("/api/v1/projects", headers=headers, params={"limit": 2}).json()
    second = client.get("/api/v1/projects", headers=headers, params={"limit": 2, "offset": 2}).json()
    last = client.get("/api/v1/projects", headers=headers, params={"limit": 2, "offset": 4}).json()

    assert (first["total"], first["limit"], first["offset"]) == (5, 2, 0)
    assert [p["name"] for p in first["items"]] == ["P0", "P4"]
    assert [p["name"] for p in second["items"]] == ["P3", "P2"]
    assert (last["total"], [p["name"] for p in last["items"]]) == (5, ["P1"])


def test_list_searches_names_case_insensitively(client, make_user, make_workspace, make_project):
    owner = make_user()
    ws = make_workspace(owner)
    for name in ("Mobile app", "Checkout MOBILE", "Web portal", "100%_done"):
        make_project(ws.id, owner, name)
    headers = workspace_headers(owner, ws.id)

    page = client.get("/api/v1/projects", headers=headers, params={"q": "mobile", "limit": 1}).json()
    assert page["total"] == 2
    assert len(page["items"]) == 1

    names = {p["name"] for p in client.get("/api/v1/projects", headers=headers, params={"q": " Mobile "}).json()["items"]}
    assert names == {"Mobile app", "Checkout MOBILE"}
    literal = client.get("/api/v1/projects", headers=headers, params={"q": "%_"}).json()
    assert [p["name"] for p in literal["items"]] == ["100%_done"]


def test_search_only_finds_projects_the_member_can_see(
    client, make_user, make_workspace, add_member, make_project, add_project_member
):
    owner, member = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, member, "member")
    shared = make_project(ws.id, owner, "Alpha shared")
    make_project(ws.id, owner, "Alpha private")
    add_project_member(shared.id, member, "viewer")

    page = client.get("/api/v1/projects", headers=workspace_headers(member, ws.id), params={"q": "alpha"}).json()

    assert (page["total"], [p["name"] for p in page["items"]]) == (1, ["Alpha shared"])


def test_last_viewed_order_is_per_user(client, make_user, make_workspace, add_member, make_project):
    owner, admin = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    first = make_project(ws.id, owner, "First")
    make_project(ws.id, owner, "Second")

    client.put(f"/api/v1/projects/{first.id}/last-viewed", headers=auth_headers(owner))

    mine = client.get("/api/v1/projects", headers=workspace_headers(owner, ws.id)).json()["items"]
    theirs = client.get("/api/v1/projects", headers=workspace_headers(admin, ws.id)).json()["items"]
    assert [p["name"] for p in mine] == ["First", "Second"]
    assert [p["name"] for p in theirs] == ["Second", "First"]
    assert all(p["lastViewedAt"] is None for p in theirs)


def test_marking_a_project_viewed_twice_keeps_one_row(client, make_user, make_workspace, make_project, db):
    owner = make_user()
    ws = make_workspace(owner)
    project = make_project(ws.id, owner)

    client.put(f"/api/v1/projects/{project.id}/last-viewed", headers=auth_headers(owner))
    client.put(f"/api/v1/projects/{project.id}/last-viewed", headers=auth_headers(owner))

    rows = db.scalars(select(ProjectView).where(ProjectView.project_id == project.id)).all()
    assert [(r.user_id) for r in rows] == [owner.id]


def test_marking_an_inaccessible_project_viewed_is_refused(client, make_user, make_workspace, make_project, db):
    owner, outsider = make_user(), make_user()
    ws = make_workspace(owner)
    project = make_project(ws.id, owner)

    resp = client.put(f"/api/v1/projects/{project.id}/last-viewed", headers=auth_headers(outsider))

    assert resp.status_code == 403
    assert db.scalars(select(ProjectView)).first() is None


def test_members_see_only_projects_they_have_a_role_in(
    client, make_user, make_workspace, add_member, make_project, add_project_member
):
    owner, member, admin = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, member, "member")
    add_member(ws.id, admin, "admin")
    shared = make_project(ws.id, owner, "Shared")
    make_project(ws.id, owner, "Private")
    add_project_member(shared.id, member, "viewer")

    member_items = client.get("/api/v1/projects", headers=workspace_headers(member, ws.id)).json()["items"]
    admin_items = client.get("/api/v1/projects", headers=workspace_headers(admin, ws.id)).json()["items"]

    assert [(p["name"], p["role"]) for p in member_items] == [("Shared", "viewer")]
    assert sorted((p["name"], p["role"]) for p in admin_items) == [("Private", "admin"), ("Shared", "admin")]


def test_list_is_scoped_to_the_workspace_in_the_header(client, make_user, make_workspace, make_project):
    owner = make_user()
    ws_a = make_workspace(owner, "A")
    ws_b = make_workspace(owner, "B")
    make_project(ws_a.id, owner, "In A")
    make_project(ws_b.id, owner, "In B")

    items = client.get("/api/v1/projects", headers=workspace_headers(owner, ws_b.id)).json()["items"]

    assert [p["name"] for p in items] == ["In B"]


# --- Read -------------------------------------------------------------------------


def test_project_detail_needs_a_project_role_or_workspace_admin(
    client, make_user, make_workspace, add_member, make_project, add_project_member
):
    owner, admin, member, viewer, outsider = make_user(), make_user(), make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    add_member(ws.id, member, "member")
    add_member(ws.id, viewer, "viewer")
    project = make_project(ws.id, owner)
    add_project_member(project.id, viewer, "viewer")
    url = f"/api/v1/projects/{project.id}"

    assert client.get(url, headers=auth_headers(owner)).json()["role"] == "owner"
    assert client.get(url, headers=auth_headers(admin)).json()["role"] == "admin"
    assert client.get(url, headers=auth_headers(viewer)).json()["role"] == "viewer"
    assert client.get(url, headers=auth_headers(member)).status_code == 403
    assert client.get(url, headers=auth_headers(outsider)).status_code == 403


def test_unknown_project_is_404(client, make_user):
    resp = client.get(f"/api/v1/projects/{uuid.uuid4()}", headers=auth_headers(make_user()))
    assert resp.status_code == 404


def test_a_removed_workspace_member_loses_their_project_role(
    client, make_user, make_workspace, add_member, make_project, add_project_member, db
):
    owner, editor = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, editor, "member")
    project = make_project(ws.id, owner)
    add_project_member(project.id, editor, "editor")

    assert client.delete(f"/api/v1/workspaces/{ws.id}/members/{editor.id}", headers=auth_headers(owner)).status_code == 204

    assert editor.id not in _project_roles(db, project.id)
    assert client.get(f"/api/v1/projects/{project.id}", headers=auth_headers(editor)).status_code == 403


# --- Update -----------------------------------------------------------------------


def test_project_admins_update_a_project(client, make_user, make_workspace, add_member, make_project, add_project_member, db):
    owner, project_admin = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, project_admin, "member")
    project = make_project(ws.id, owner)
    add_project_member(project.id, project_admin, "admin")

    resp = client.patch(
        f"/api/v1/projects/{project.id}",
        headers=auth_headers(project_admin),
        json={"name": "Renamed", "status": "archived", "externalLinks": [JIRA_LINK]},
    )

    assert resp.status_code == 200
    assert resp.json()["name"] == "Renamed"
    assert resp.json()["status"] == "archived"
    row = db.get(Project, project.id)
    assert (row.name, row.status, row.description) == ("Renamed", "archived", "")
    assert row.external_links[0]["externalKey"] == "ACME"


def test_editors_and_viewers_cannot_update_a_project(
    client, make_user, make_workspace, add_member, make_project, add_project_member, db
):
    owner, editor, viewer = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, editor)
    add_member(ws.id, viewer)
    project = make_project(ws.id, owner, "Original")
    add_project_member(project.id, editor, "editor")
    add_project_member(project.id, viewer, "viewer")

    for user in (editor, viewer):
        resp = client.patch(f"/api/v1/projects/{project.id}", headers=auth_headers(user), json={"name": "Hijacked"})
        assert resp.status_code == 403
    assert db.get(Project, project.id).name == "Original"


def test_workspace_admin_updates_a_project_they_have_no_role_in(client, make_user, make_workspace, add_member, make_project):
    owner, admin = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    project = make_project(ws.id, owner)

    resp = client.patch(f"/api/v1/projects/{project.id}", headers=auth_headers(admin), json={"description": "Notes"})

    assert resp.status_code == 200
    assert resp.json()["description"] == "Notes"


def test_update_rejects_unknown_status_and_blank_name(client, make_user, make_workspace, make_project):
    owner = make_user()
    ws = make_workspace(owner)
    project = make_project(ws.id, owner)
    url = f"/api/v1/projects/{project.id}"

    assert client.patch(url, headers=auth_headers(owner), json={"status": "deleted"}).status_code == 422
    assert client.patch(url, headers=auth_headers(owner), json={"name": " "}).status_code == 422


def test_update_cannot_link_an_external_project_already_linked_elsewhere(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner)
    headers = workspace_headers(owner, ws.id)
    client.post("/api/v1/projects", headers=headers, json={"name": "A", "externalLinks": [JIRA_LINK]})
    b = client.post("/api/v1/projects", headers=headers, json={"name": "B"}).json()

    resp = client.patch(f"/api/v1/projects/{b['id']}", headers=headers, json={"externalLinks": [JIRA_LINK]})
    assert resp.status_code == 409
    # Re-saving a project's own links is fine.
    a_id = next(p["id"] for p in client.get("/api/v1/projects", headers=headers).json()["items"] if p["name"] == "A")
    resp = client.patch(f"/api/v1/projects/{a_id}", headers=headers, json={"externalLinks": [JIRA_LINK]})
    assert resp.status_code == 200


# --- Delete -----------------------------------------------------------------------


def test_deleting_a_project_removes_its_members_and_views(
    client, make_user, make_workspace, add_member, make_project, add_project_member, db
):
    owner, viewer = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, viewer)
    project = make_project(ws.id, owner)
    add_project_member(project.id, viewer, "viewer")
    client.put(f"/api/v1/projects/{project.id}/last-viewed", headers=auth_headers(viewer))

    resp = client.delete(f"/api/v1/projects/{project.id}", headers=auth_headers(owner))

    assert resp.status_code == 204
    assert db.get(Project, project.id) is None
    assert db.scalars(select(ProjectMember).where(ProjectMember.project_id == project.id)).first() is None
    assert db.scalars(select(ProjectView).where(ProjectView.project_id == project.id)).first() is None


def test_workspace_admin_deletes_a_members_project_but_an_editor_cannot(
    client, make_user, make_workspace, add_member, make_project, add_project_member, db
):
    owner, member, editor = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, member)
    add_member(ws.id, editor)
    project = make_project(ws.id, member)
    add_project_member(project.id, editor, "editor")

    assert client.delete(f"/api/v1/projects/{project.id}", headers=auth_headers(editor)).status_code == 403
    assert db.get(Project, project.id) is not None
    assert client.delete(f"/api/v1/projects/{project.id}", headers=auth_headers(owner)).status_code == 204
    assert db.get(Project, project.id) is None


def test_delete_is_for_workspace_admins_owner_and_the_creator_only(
    client, make_user, make_workspace, add_member, make_project, add_project_member, db
):
    owner, admin, creator, project_admin, other = (make_user() for _ in range(5))
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    for user in (creator, project_admin, other):
        add_member(ws.id, user, "member")

    def can_delete(project_id, user) -> bool:
        detail = client.get(f"/api/v1/projects/{project_id}", headers=auth_headers(user)).json()
        listed = client.get("/api/v1/projects", headers=workspace_headers(user, ws.id)).json()["items"]
        [row] = [p for p in listed if p["id"] == str(project_id)]
        assert row["canDelete"] == detail["canDelete"]
        return detail["canDelete"]

    # The creator (a plain workspace member) deletes their own project.
    mine = make_project(ws.id, creator, name="Mine")
    add_project_member(mine.id, project_admin, "admin")
    add_project_member(mine.id, other, "editor")
    assert can_delete(mine.id, creator) and can_delete(mine.id, owner) and can_delete(mine.id, admin)
    # A project admin who is neither a workspace admin nor the creator cannot, nor can an editor.
    assert not can_delete(mine.id, project_admin) and not can_delete(mine.id, other)
    for user in (project_admin, other):
        assert client.delete(f"/api/v1/projects/{mine.id}", headers=auth_headers(user)).status_code == 403
    assert client.delete(f"/api/v1/projects/{mine.id}", headers=auth_headers(creator)).status_code == 204
    assert db.get(Project, mine.id) is None

    # Workspace admin and workspace owner delete a project they did not create.
    for deleter in (admin, owner):
        project = make_project(ws.id, creator, name=f"By {deleter.id}")
        assert client.delete(f"/api/v1/projects/{project.id}", headers=auth_headers(deleter)).status_code == 204

    # A project without a recorded creator: workspace admins/owner only.
    legacy = make_project(ws.id, creator, name="Legacy")
    db.get(Project, legacy.id).created_by_id = None
    db.commit()
    assert not can_delete(legacy.id, creator)
    assert client.delete(f"/api/v1/projects/{legacy.id}", headers=auth_headers(creator)).status_code == 403
    assert client.delete(f"/api/v1/projects/{legacy.id}", headers=auth_headers(admin)).status_code == 204


def test_deleting_a_workspace_deletes_its_projects(client, make_user, make_workspace, make_project, db):
    owner = make_user()
    ws = make_workspace(owner)
    project = make_project(ws.id, owner)

    assert client.delete(f"/api/v1/workspaces/{ws.id}", headers=auth_headers(owner)).status_code == 204

    assert db.get(Project, project.id) is None
