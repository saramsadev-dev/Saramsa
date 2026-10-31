"""Core HTTP behaviour of the FastAPI app: auth, errors, throttling, headers."""

from authentication.models import UserAccount
from tests.factories import create


def _user(**kw):
    defaults = dict(id="user_core", email="core@example.com", password="", profile={"role": "user"})
    defaults.update(kw)
    return create(UserAccount, **defaults)


def test_root_liveness(api_client):
    resp = api_client.get("/")
    assert resp.status_code == 200
    assert resp.data["success"] is True
    assert resp.data["data"] == {"status": "ok", "service": "saramsa-api"}
    assert "x-request-id" in resp.headers


def test_request_id_is_echoed(api_client):
    resp = api_client.get("/", headers={"X-Request-ID": "abc-123"})
    assert resp.headers["x-request-id"] == "abc-123"


def test_protected_endpoint_requires_auth(api_client):
    resp = api_client.get("/api/performance/")
    assert resp.status_code == 401
    assert resp.data["type"].endswith("/unauthorized")
    assert resp.data["detail"] == "Authentication credentials were not provided or are invalid."
    assert "www-authenticate" not in resp.headers  # the Django handler never sent it


def test_invalid_token_is_401_even_on_public_endpoint(api_client):
    resp = api_client.get("/", headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code == 401


def test_valid_token_authenticates(api_client):
    user = _user()
    api_client.force_authenticate(user)
    resp = api_client.get("/api/performance/")
    assert resp.status_code == 200, resp.data


def test_inactive_user_rejected(api_client):
    user = _user(is_active=False)
    api_client.force_authenticate(user)
    assert api_client.get("/api/performance/").status_code == 401


def test_non_admin_cannot_reset_performance(api_client):
    api_client.force_authenticate(_user())
    resp = api_client.post("/api/performance/reset/")
    assert resp.status_code == 403
    assert resp.data["title"] == "Forbidden"


def test_unknown_route_is_problem_json_404(api_client):
    resp = api_client.get("/api/does-not-exist/")
    assert resp.status_code == 404
    assert resp.data["type"].endswith("/not-found")


def test_missing_trailing_slash_is_404_like_django(api_client):
    assert api_client.get("/api/health").status_code == 404


def test_malformed_json_is_400_when_the_handler_reads_the_body(api_client):
    resp = api_client.post("/api/auth/login/", content=b"{bad", headers={"Content-Type": "application/json"})
    assert resp.status_code == 400
    assert "JSON parse error" in resp.data["detail"]


def test_throttle_returns_429(api_client, monkeypatch):
    from apis.config import settings

    monkeypatch.setitem(settings.DEFAULT_THROTTLE_RATES, "anon", "2/minute")
    codes = [api_client.get("/").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_malformed_json_ignored_by_handler_that_does_not_read_body(api_client):
    """DRF parsed the body lazily: a view that never touches request.data
    doesn't fail on a malformed body."""
    resp = api_client.get("/", content=b"{bad", headers={"Content-Type": "application/json", "Content-Length": "4"})
    assert resp.status_code == 200


def test_wrong_method_is_405_not_a_later_route(api_client):
    """Django resolved the first matching path, then 405'd an unsupported
    method; it never fell through to a later parameterised route."""
    api_client.force_authenticate(_user())
    resp = api_client.delete("/api/integrations/azure/")
    assert resp.status_code == 405
    assert resp.data["detail"] == 'Method "DELETE" not allowed.'


def test_same_path_other_method_still_dispatches(api_client):
    api_client.force_authenticate(_user())
    assert api_client.get("/api/auth/me/").status_code == 200


def test_shared_task_uses_configured_app_in_worker_threads():
    import threading

    from apis.infrastructure.celery import app as celery_app
    from feedback_analysis.tasks import __dict__ as tasks_ns  # noqa: F401
    from celery import current_app

    seen = {}
    thread = threading.Thread(target=lambda: seen.setdefault("app", current_app._get_current_object()))
    thread.start()
    thread.join()
    assert seen["app"] is celery_app
