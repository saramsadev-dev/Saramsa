"""Two workspaces and the scoped routes of the app, for the isolation and role tests
(``test_workspace_isolation.py``, ``test_route_roles.py``).

``build_world(client, monkeypatch)`` makes workspace A, with a project holding real data (a
taxonomy, pasted feedback, a finished analysis run, generated work items, a discovery, a Slack
account and feedback source, an invite), and workspace B with an empty project. Azure OpenAI and
Slack are scripted through ``monkeypatch`` with the repo's fakes, so no request leaves the process.

``ROUTES`` lists every route scoped to a project, a workspace or an integration account, read from
``app.routes``; ``call(world, route, user, ids, workspace_id)`` calls one with ids substituted, the
query parameters it takes that name an object, and a body its owner could send.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi.routing import APIRoute
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import Base, engine, import_all_models, session_scope
from app.features.analysis.tests.fixtures import FEATURES, FEEDBACK, ScriptedAzure
from app.features.identity import create_user
from app.features.identity.tests.fixtures import DEFAULT_PASSWORD, auth_headers
from app.features.integrations.providers import _http
from app.features.integrations.tests.fakes import SLACK, SLACK_CLIENT_ID, SLACK_CLIENT_SECRET, SLACK_REDIRECT_URI, FakeHttp
from app.features.projects import service as projects
from app.features.projects.models import ProjectMember
from app.features.projects.schemas import ProjectCreate
from app.features.work_items.tests.fixtures import ScriptedWorkItemsLlm
from app.features.workspaces import WorkspaceContext, get_member_role
from app.features.workspaces import service as workspaces
from app.features.workspaces.models import WorkspaceMember
from app.features.workspaces.tests.fixtures import workspace_headers
from app.infrastructure.llm import client as llm_client
from app.main import create_app

PATH_PARAM = re.compile(r"\{(\w+)\}")
#: Routes outside tenant scoping: platform-admin prompts (global by design), the Stripe webhook
#: (signature-checked, no user) and the Slack OAuth callback (state-checked, no user).
UNSCOPED = ("/api/v1/admin/", "/api/v1/billing/stripe-webhook", "/api/v1/integrations/slack/oauth/callback")
#: Path parameters naming the tenant itself; the others name something inside it.
SCOPE_PARAMS = {"project_id", "workspace_id"}

SECRET_PROJECT = "Secret Project Alpha"
SECRET_WORKSPACE = "Victim Co"
SECRET_INVITEE = "invitee@victim.example"


# --- routes ---------------------------------------------------------------------------------------


def _has_workspace_header(dependant) -> bool:
    return any(h.alias.lower() == "x-workspace-id" for h in dependant.header_params) or any(
        _has_workspace_header(d) for d in dependant.dependencies
    )


def _query_names(dependant) -> set[str]:
    names = {q.alias for q in dependant.query_params}
    for d in dependant.dependencies:
        names |= _query_names(d)
    return names


@dataclass(frozen=True)
class ScopedRoute:
    method: str
    path: str
    query: frozenset[str]

    @property
    def params(self) -> list[str]:
        return PATH_PARAM.findall(self.path)

    @property
    def child_params(self) -> list[str]:
        return [p for p in self.params if p not in SCOPE_PARAMS]

    @property
    def mutating(self) -> bool:
        return self.method != "GET"

    def __str__(self) -> str:
        return f"{self.method} {self.path}"


def scoped_routes() -> list[ScopedRoute]:
    routes = []
    for route in create_app().routes:
        if not isinstance(route, APIRoute) or route.path.startswith(UNSCOPED):
            continue
        scoped_path = {"project_id", "workspace_id", "account_id"} & set(PATH_PARAM.findall(route.path))
        if not (scoped_path or _has_workspace_header(route.dependant)):
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            routes.append(ScopedRoute(method, route.path, frozenset(_query_names(route.dependant))))
    return routes


ROUTES = scoped_routes()


# --- the world ------------------------------------------------------------------------------------


def make_user(email: str | None = None, **names):
    with session_scope() as session:
        return create_user(session, email=email or f"user-{uuid.uuid4().hex[:10]}@example.com",
                           password=DEFAULT_PASSWORD, **names)


def add_member(workspace_id, user, role: str) -> None:
    with session_scope() as session:
        session.add(WorkspaceMember(workspace_id=workspace_id, user_id=user.id, role=role))


def add_project_member(project_id, workspace_id, user, role: str) -> None:
    with session_scope() as session:
        session.add(ProjectMember(project_id=project_id, workspace_id=workspace_id, user_id=user.id, role=role))


def _workspace_and_project(owner, workspace_name: str, project_name: str):
    with session_scope() as session:
        ws = workspaces.create_workspace(session, owner, name=workspace_name, description="")
    with session_scope() as session:
        ctx = WorkspaceContext(id=ws.id, name="", role=get_member_role(session, ws.id, owner.id), user=owner)
        project = projects.create_project(session, ctx, ProjectCreate(name=project_name, description=""))
    return ws, project


@dataclass
class World:
    client: object
    owner_a: object
    member_a: object  # a member of workspace A, a viewer of its project
    ids: dict[str, str]  # A's ids, by path-parameter name
    owner_b: object
    workspace_b: str
    project_b: str
    fake_http: FakeHttp

    def a_fingerprint(self) -> dict[str, str]:
        """A digest of every row of A's, per table: any insert, update or delete in A changes it."""
        p, w = self.ids["project_id"], self.ids["workspace_id"]
        users = [str(self.owner_a.id), str(self.member_a.id)]
        out = {}
        with engine.connect() as conn:
            for table in Base.metadata.sorted_tables:
                cols = set(table.c.keys())
                if table.name == "audit_events":
                    # The audit trail records every write attempt, including the refused ones
                    # these tests make (outcome "denied"): appending to it is expected, not a leak.
                    continue
                if table.name == "workspaces":
                    where, args = "id = :w", {"w": w}
                elif table.name == "users":
                    where, args = "id = ANY(CAST(:u AS uuid[]))", {"u": users}
                elif table.name == "comment_extractions":
                    where, args = "run_id IN (SELECT id FROM analysis_runs WHERE project_id = :p)", {"p": p}
                elif "project_id" in cols and "workspace_id" in cols:
                    where, args = "project_id = :p OR workspace_id = :w", {"p": p, "w": w}
                elif "project_id" in cols:
                    where, args = "project_id = :p", {"p": p}
                elif "workspace_id" in cols:
                    where, args = "workspace_id = :w", {"w": w}
                else:
                    continue
                out[table.name] = conn.scalar(
                    text(f'SELECT md5(coalesce(string_agg(t::text, \'|\' ORDER BY t.id), \'\')) FROM "{table.name}" t '
                         f"WHERE {where}"),
                    args,
                )
        return out


def build_world(client, monkeypatch) -> World:
    """See the module docstring. ``monkeypatch`` scripts Azure OpenAI and Slack for as long as it lives."""
    settings = get_settings()
    monkeypatch.setattr(settings, "analysis_retry_backoff_seconds", 0.0)
    llm = ScriptedWorkItemsLlm(analysis_handler=ScriptedAzure().handler)
    http = httpx.Client(transport=httpx.MockTransport(llm.handler))
    monkeypatch.setattr(llm_client, "_client", llm_client.create_client(settings, http_client=http))
    fake_http = FakeHttp()
    monkeypatch.setattr(_http, "transport", httpx.MockTransport(fake_http.handler))
    for name, value in {"slack_client_id": SLACK_CLIENT_ID, "slack_client_secret": SLACK_CLIENT_SECRET,
                        "slack_redirect_uri": SLACK_REDIRECT_URI, "slack_team_id": ""}.items():
        monkeypatch.setattr(settings, name, value)

    owner_a = make_user(f"owner-a-{uuid.uuid4().hex[:6]}@victim.example", first_name="Alice")
    ws_a, project_a = _workspace_and_project(owner_a, SECRET_WORKSPACE, SECRET_PROJECT)
    member_a = make_user()
    add_member(ws_a.id, member_a, "member")
    add_project_member(project_a.id, ws_a.id, member_a, "viewer")
    h = auth_headers(owner_a)
    wh = workspace_headers(owner_a, ws_a.id)
    p = f"/api/v1/projects/{project_a.id}"

    def ok(resp, status=200):
        assert resp.status_code == status, resp.text
        return resp.json()

    ok(client.put(f"{p}/feature-taxonomy", headers=h, json={"features": FEATURES}))
    dataset_id = ok(client.post(f"{p}/feedback-datasets", headers=h,
                                json={"name": "Pasted", "items": [{"text": t} for t in FEEDBACK]}), 201)["id"]
    run = ok(client.post(f"{p}/analysis-runs", headers=h, json={"datasetId": dataset_id, "generateUserStories": False}), 202)
    assert run["status"] == "completed", run
    story = ok(client.post(f"{p}/user-stories", headers=h, json={"analysisRunId": run["id"]}), 202)
    assert story["status"] == "completed", story
    work_items = ok(client.get(f"{p}/work-items", headers=h))["items"]
    discovery = ok(client.post(f"{p}/feature-taxonomy/discover", headers=h, json={"datasetId": dataset_id}), 202)

    # Slack, installed through its OAuth flow (as the integrations fixture ``slack_account`` does).
    state = parse_qs(urlparse(ok(client.get("/api/v1/integrations/slack/oauth/start", headers=wh))["authorizeUrl"]).query)
    fake_http.reply("POST", f"{SLACK}/oauth.v2.access",
                    {"ok": True, "access_token": "xoxb-test-bot", "team": {"id": "T1", "name": "Acme Slack"}})
    done = client.get("/api/v1/integrations/slack/oauth/callback",
                      params={"code": "c", "state": state["state"][0]}, follow_redirects=False)
    assert done.headers["location"].endswith("slack_connected=true"), done.headers["location"]
    fake_http.routes.clear()
    [account] = ok(client.get("/api/v1/integrations", headers=wh))["items"]
    source = ok(client.post(f"{p}/feedback-sources", headers=h, json={
        "provider": "slack", "integrationAccountId": account["id"], "channelId": "C1", "channelName": "feedback"}), 201)
    invite = ok(client.post(f"/api/v1/workspaces/{ws_a.id}/invites", headers=h, json={"email": SECRET_INVITEE}), 201)

    owner_b = make_user(f"owner-b-{uuid.uuid4().hex[:6]}@attacker.example")
    ws_b, project_b = _workspace_and_project(owner_b, "Attacker Inc", "Attacker project")

    ids = {
        "workspace_id": str(ws_a.id),
        "project_id": str(project_a.id),
        "dataset_id": dataset_id,
        "run_id": run["id"],
        "story_id": story["id"],
        "work_item_id": work_items[0]["id"],
        "work_item_id_2": work_items[1]["id"],
        "discovery_id": discovery["id"],
        "account_id": account["id"],
        "source_id": source["id"],
        "invite_id": invite["id"],
        "user_id": str(member_a.id),
        "feature_key": "delivery_time",
    }
    return World(client, owner_a, member_a, ids, owner_b, str(ws_b.id), str(project_b.id), fake_http)


def clean_database() -> None:
    """What ``app/conftest.py`` does after each test, for a module that shares one world."""
    import_all_models()
    statements = "; ".join(f'DELETE FROM "{t.name}"' for t in reversed(Base.metadata.sorted_tables))
    with engine.begin() as conn:
        conn.exec_driver_sql(statements)


# --- calling a route ------------------------------------------------------------------------------

#: Query parameters that name an object, and the id they get.
QUERY = {"datasetId": "dataset_id", "runId": "run_id", "baseRunId": "run_id", "analysisRunId": "run_id",
         "userStoryId": "story_id", "projectIds": "project_id"}


def body(route: ScopedRoute, ids: dict[str, str]):
    """A request body the route would accept from its owner, naming A's objects where it names any."""
    bodies = {
        ("PATCH", "/workspaces/{workspace_id}"): {"name": "Renamed"},
        ("POST", "/workspaces/{workspace_id}/transfer-ownership"): {"userId": ids["user_id"]},
        ("PATCH", "/workspaces/{workspace_id}/members/{user_id}"): {"role": "admin"},
        ("POST", "/workspaces/{workspace_id}/invites"): {"email": "new@attacker.example"},
        ("POST", "/projects"): {"name": "New"},
        ("PATCH", "/projects/{project_id}"): {"name": "Renamed"},
        ("PUT", "/projects/{project_id}/members/{user_id}"): {"role": "admin"},
        ("POST", "/integrations"): {"provider": "linear", "token": "lin_api_x"},
        ("POST", "/integrations/asana-workspaces"): {"token": "asana-token"},
        ("POST", "/projects/{project_id}/feedback-datasets"): {"name": "x", "items": [{"text": "hello there"}]},
        ("POST", "/projects/{project_id}/feedback-sources"): {
            "provider": "slack", "integrationAccountId": ids["account_id"], "channelId": "C9", "channelName": "x"},
        ("PUT", "/projects/{project_id}/feature-taxonomy"): {"features": FEATURES},
        ("POST", "/projects/{project_id}/feature-taxonomy/discover"): {"datasetId": ids["dataset_id"]},
        ("POST", "/projects/{project_id}/analysis-runs"): {"datasetId": ids["dataset_id"], "generateUserStories": False},
        ("PATCH", "/projects/{project_id}/analysis-runs/{run_id}"): {"name": "Renamed"},
        ("POST", "/projects/{project_id}/user-stories"): {"analysisRunId": ids["run_id"]},
        ("POST", "/projects/{project_id}/user-stories/bulk-delete"): {"ids": [ids["story_id"]]},
        ("PATCH", "/projects/{project_id}/user-stories/{story_id}"): {"title": "Renamed"},
        ("POST", "/projects/{project_id}/work-items/bulk-delete"): {"ids": [ids["work_item_id"]]},
        ("POST", "/projects/{project_id}/work-items/bulk-approve"): {"ids": [ids["work_item_id"]]},
        ("POST", "/projects/{project_id}/work-items/quality-check"): {"ids": [ids["work_item_id"]]},
        ("POST", "/projects/{project_id}/work-items/push"): {"ids": [ids["work_item_id"]]},
        ("POST", "/projects/{project_id}/work-items/merge"): {
            "sourceId": ids["work_item_id"], "targetId": ids["work_item_id_2"]},
        ("PATCH", "/projects/{project_id}/work-items/{work_item_id}"): {"title": "Renamed"},
        ("POST", "/projects/{project_id}/work-items/{work_item_id}/rewrite"): {"instruction": "Shorter"},
        ("POST", "/projects/{project_id}/work-items/{work_item_id}/dismiss"): {"reason": "not_relevant"},
        ("POST", "/projects/{project_id}/work-items/{work_item_id}/snooze"): {"days": 7},
    }
    default = {} if route.method in ("POST", "PUT", "PATCH") else None
    return bodies.get((route.method, route.path.removeprefix("/api/v1")), default)


def names_objects_in_body(route: ScopedRoute) -> bool:
    marker = "__object_id__"
    return marker in str(body(route, {k: marker for k in (
        "account_id", "dataset_id", "run_id", "story_id", "work_item_id", "work_item_id_2", "user_id")}))


def call(world: World, route: ScopedRoute, user, ids: dict[str, str], workspace_id: str):
    url = PATH_PARAM.sub(lambda m: ids[m.group(1)], route.path)
    params = {name: ids[key] for name, key in QUERY.items() if name in route.query}
    if "groupBy" in route.query:
        params["groupBy"] = "plan"
    headers = workspace_headers(user, workspace_id)
    if route.path.endswith("/feedback-uploads"):
        files = {"file": ("feedback.csv", b"comment\nThe app is slow to load every morning.\n", "text/csv")}
        return world.client.request(route.method, url, headers=headers, params=params, files=files)
    return world.client.request(route.method, url, headers=headers, params=params, json=body(route, ids))


def a_secrets(world: World) -> tuple[str, ...]:
    return (SECRET_PROJECT, SECRET_WORKSPACE, SECRET_INVITEE, FEEDBACK[0], world.owner_a.email)
