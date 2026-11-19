"""Behaviour of the shared foundation: health probes, error format, tokens, jobs, rate limiting."""

from __future__ import annotations

import uuid

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import Conflict, NotFound, Unauthorized
from app.core.rate_limit import SlidingWindowLimiter
from app.core.security import create_token, decode_token, hash_password, verify_password
from app.jobs.runner import enqueue, job, registered_jobs


def _app_with(router: APIRouter) -> TestClient:
    from app.main import create_app

    app = create_app()
    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False)


def test_liveness_probe_answers_without_touching_dependencies(client):
    for path in ("/health/live", "/api/v1/health/live"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}


def test_readiness_probe_reports_database_up(client):
    resp = client.get("/api/v1/health/ready")
    assert resp.status_code == 200
    assert resp.json()["database"] == "up"


def test_app_errors_use_the_standard_error_body():
    router = APIRouter()

    @router.get("/boom/missing")
    def missing():
        raise NotFound("Project not found", details={"projectId": "p1"})

    @router.get("/boom/conflict")
    def conflict():
        raise Conflict("Email already registered")

    c = _app_with(router)
    resp = c.get("/boom/missing")
    assert resp.status_code == 404
    assert resp.json() == {
        "error": {"code": "not_found", "message": "Project not found", "details": {"projectId": "p1"}}
    }
    resp = c.get("/boom/conflict")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "conflict"


class _Body(BaseModel):
    name: str
    size: int


def test_invalid_input_returns_422_listing_the_bad_fields():
    router = APIRouter()

    @router.post("/boom/validate")
    def validate(body: _Body):
        return {"ok": True}

    resp = _app_with(router).post("/boom/validate", json={"name": "x", "size": "not-a-number"})
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "validation_failed"
    assert [f["field"] for f in error["details"]["fields"]] == ["size"]


def test_unknown_route_and_unexpected_errors_keep_the_error_body():
    router = APIRouter()

    @router.get("/boom/crash")
    def crash():
        raise RuntimeError("database exploded")

    c = _app_with(router)
    resp = c.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"

    resp = c.get("/boom/crash")
    assert resp.status_code == 500
    assert resp.json()["error"] == {"code": "internal_error", "message": "Something went wrong", "details": {}}


def test_access_token_round_trips_and_wrong_or_tampered_tokens_are_rejected():
    user_id = uuid.uuid4()
    access = create_token(user_id, "access")
    refresh = create_token(user_id, "refresh")

    claims = decode_token(access, "access")
    assert claims.user_id == user_id
    assert claims.token_type == "access"

    with pytest.raises(Unauthorized):
        decode_token(refresh, "access")
    with pytest.raises(Unauthorized):
        decode_token(access[:-2] + "xx", "access")
    assert decode_token(refresh, "refresh").token_id != claims.token_id


def test_passwords_verify_only_against_their_own_hash():
    stored = hash_password("correct horse")
    assert verify_password("correct horse", stored)
    assert not verify_password("wrong horse", stored)
    assert not verify_password("correct horse", "")


def test_inline_runner_executes_the_registered_handler_with_its_payload():
    seen: list[dict] = []
    name = f"test.record_{uuid.uuid4().hex}"

    @job(name)
    def record(payload):
        seen.append(payload)

    run_id = enqueue(name, {"analysis_run_id": "abc"})
    assert run_id.startswith("inline-")
    assert seen == [{"analysis_run_id": "abc"}]


def test_a_job_can_declare_a_cron_schedule_and_the_inline_runner_still_runs_it_on_demand():
    seen: list[dict] = []
    name = f"test.periodic_{uuid.uuid4().hex}"

    @job(name, cron="*/15 * * * *")
    def periodic(payload):
        seen.append(payload)

    assert registered_jobs()[name].cron == "*/15 * * * *"
    enqueue(name, {})
    assert seen == [{}]


def test_jobs_have_no_cron_schedule_by_default():
    name = f"test.plain_{uuid.uuid4().hex}"
    job(name)(lambda payload: None)

    assert registered_jobs()[name].cron is None


def test_enqueueing_an_unknown_job_fails_fast():
    with pytest.raises(LookupError):
        enqueue("nobody.registered_this", {})


def test_rate_limiter_blocks_after_the_limit_within_the_window():
    limiter = SlidingWindowLimiter()
    assert [limiter.hit("login:1.2.3.4", 3, 60) for _ in range(4)] == [True, True, True, False]
    assert limiter.hit("login:5.6.7.8", 3, 60)
