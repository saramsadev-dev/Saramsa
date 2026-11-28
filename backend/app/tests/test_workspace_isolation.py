"""Tenant isolation over every scoped route, enumerated from ``app.routes`` (see ``tenants.py``).

For each route scoped to a project, a workspace or an integration account, the owner of workspace B:

- *foreign scope*: sending A's ids (and ``X-Workspace-Id: A``) gets 403 or 404, none of A's data,
  and changes no row of A's;
- *own scope, foreign objects*: naming B's own project/workspace but A's run, work item, dataset,
  account... (in the path, the query or the body) gets none of A's data and changes no row of A's;
  an A object in the path is a 403/404.

The checks never change A, so the module builds the two workspaces once and shares them (each test
also checks A is unchanged, so a leak can't hide behind an earlier one). New routes are picked up
automatically; the enumeration fails on any path parameter the world can't fill in.
"""

from __future__ import annotations

import pytest

from app.infrastructure.tests.conftest import _reset_llm_state  # noqa: F401
from app.tests.tenants import QUERY, ROUTES, a_secrets, build_world, call, clean_database, names_objects_in_body


@pytest.fixture(autouse=True)
def _clean_state():
    """Overrides app/conftest.py's per-test cleanup: this module shares one world (cleaned at the end)."""
    yield


@pytest.fixture(scope="module")
def world(_app):
    from fastapi.testclient import TestClient

    with pytest.MonkeyPatch.context() as mp:
        yield build_world(TestClient(_app), mp)
    clean_database()


def _assert_no_a_data(resp, world):
    for secret in a_secrets(world):
        assert secret not in resp.text, f"leaked {secret!r}: {resp.status_code} {resp.text[:300]}"


def test_the_enumeration_covers_the_scoped_routes(world):
    assert len(ROUTES) > 60
    assert {p for r in ROUTES for p in r.params} <= set(world.ids)


@pytest.mark.parametrize("route", ROUTES, ids=str)
def test_a_member_of_another_workspace_cannot_reach_its_routes(world, route):
    before = world.a_fingerprint()

    resp = call(world, route, world.owner_b, world.ids, world.ids["workspace_id"])

    assert resp.status_code in (403, 404), f"{route}: {resp.status_code} {resp.text[:300]}"
    _assert_no_a_data(resp, world)
    assert world.a_fingerprint() == before


OWN_SCOPE_ROUTES = [
    r for r in ROUTES if r.child_params or r.query & set(QUERY) or r.method == "GET" or names_objects_in_body(r)
]


@pytest.mark.parametrize("route", OWN_SCOPE_ROUTES, ids=str)
def test_foreign_objects_named_inside_ones_own_workspace_reach_nothing(world, route):
    before = world.a_fingerprint()
    ids = {**world.ids, "workspace_id": world.workspace_b, "project_id": world.project_b}

    resp = call(world, route, world.owner_b, ids, world.workspace_b)

    # Users and feature keys belong to no workspace: another workspace's user is just "not a
    # member here" (403/404/422), and a feature key is only a label.
    owned = [p for p in route.child_params if p not in ("user_id", "feature_key")]
    if owned:
        assert resp.status_code in (403, 404), f"{route}: {resp.status_code} {resp.text[:300]}"
    elif "user_id" in route.child_params:
        assert resp.status_code in (403, 404, 422), f"{route}: {resp.status_code} {resp.text[:300]}"
    else:
        assert resp.status_code < 500, f"{route}: {resp.status_code} {resp.text[:300]}"
    _assert_no_a_data(resp, world)
    assert world.a_fingerprint() == before
