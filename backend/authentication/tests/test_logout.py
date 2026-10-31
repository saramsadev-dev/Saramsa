"""Tests for POST /api/auth/logout/ — the LogoutView in authentication_views.

Covers the refresh-token blacklist behavior:
- A logged-out refresh token is rejected on the next /refresh attempt
- Calling logout twice (or with already-blacklisted token) is idempotent
- Missing/empty/malformed refresh tokens all return 200 (logout must
  never block on backend state — the user clicked logout, they want
  to be logged out, full stop)

Why these tests matter: the bug the LogoutView fixes is invisible —
"logout works" looks correct from the frontend's point of view either
way. Only an automated test can prove the refresh token is actually
DEAD server-side after logout, which is the security guarantee we
care about.
"""

from __future__ import annotations

from authentication.models import UserAccount
from authentication.schemas import obtain_token_pair
from authentication.services import get_authentication_service
from tests.base import DBTestCase
from tests.factories import create


def _create_user_with_refresh_token() -> tuple[UserAccount, str]:
    """Create a real UserAccount and obtain a refresh token through the
    same code path the LoginView uses in production.

    Driving the login token flow (rather than minting a token directly)
    keeps the test on the exact production path.
    """
    password = "logout-test-password-123"
    auth_service = get_authentication_service()
    user = create(
        UserAccount,
        id="logout-test-user",
        email="logout@example.com",
        password=auth_service._hash_password(password),
        first_name="Logout",
        last_name="Tester",
        is_active=True,
        profile={"role": "user"},
    )
    # Same token-issuing path POST /api/auth/login/ runs.
    token_data = obtain_token_pair("logout@example.com", password)
    return user, token_data["refresh"]


class LogoutViewBlacklistTest(DBTestCase):
    """The headline behavior: after logout, the user's refresh token must
    be blacklisted server-side so a stolen copy can't be used to obtain
    new access tokens."""

    def setUp(self) -> None:
        super().setUp()
        self.user, self.refresh = _create_user_with_refresh_token()

    def test_logout_returns_200(self) -> None:
        resp = self.client.post(
            "/api/auth/logout/",
            {"refresh": self.refresh},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)

    def test_blacklisted_refresh_token_rejected_on_next_refresh(self) -> None:
        """The actual security guarantee: logout → the same refresh token is
        rejected at /api/auth/refresh/ (it can't mint new access tokens).

        Implemented via the cache deny-list in `authentication.token_denylist`
        (SimpleJWT's DB blacklist is incompatible with our string user ids).
        refresh_access_token raises a ValidationError → HTTP 400.
        """
        self.client.post(
            "/api/auth/logout/",
            {"refresh": self.refresh},
            format="json",
        )
        refresh_resp = self.client.post(
            "/api/auth/refresh/",
            {"refresh": self.refresh},
            format="json",
        )
        self.assertGreaterEqual(refresh_resp.status_code, 400)
        self.assertLess(refresh_resp.status_code, 500)

    def test_double_logout_does_not_error(self) -> None:
        """Idempotent: calling logout twice with the same refresh token
        is fine. The second call sees an already-blacklisted token and
        swallows the exception, still returning 200 per the view's
        contract."""
        self.client.post(
            "/api/auth/logout/", {"refresh": self.refresh}, format="json"
        )
        second = self.client.post(
            "/api/auth/logout/", {"refresh": self.refresh}, format="json"
        )
        self.assertEqual(second.status_code, 200)


class LogoutViewIdempotencyTest(DBTestCase):
    """Logout must never refuse to "log out" the user just because their
    refresh token is missing, malformed, or already invalid. The endpoint
    is idempotent — its only job is server-side cleanup, and "nothing to
    clean up" is success."""

    def setUp(self) -> None:
        super().setUp()

    def test_missing_refresh_returns_200(self) -> None:
        """No refresh in body — still 200. The client may have already
        lost the token (cookies cleared, localStorage purged) and still
        wants to make the logout call."""
        resp = self.client.post("/api/auth/logout/", {}, format="json")
        self.assertEqual(resp.status_code, 200)

    def test_empty_refresh_returns_200(self) -> None:
        resp = self.client.post(
            "/api/auth/logout/", {"refresh": ""}, format="json"
        )
        self.assertEqual(resp.status_code, 200)

    def test_malformed_refresh_returns_200(self) -> None:
        """Random garbage as refresh token — still 200. RefreshToken.decode()
        will raise TokenError; the view swallows it."""
        resp = self.client.post(
            "/api/auth/logout/",
            {"refresh": "not-a-real-token-at-all"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
