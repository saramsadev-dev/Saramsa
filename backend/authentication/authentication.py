"""Bearer-token authentication for API requests."""

import logging

from apis.core.exceptions import AuthenticationFailed
from apis.core.jwt_tokens import AccessToken, TokenError

from .services import get_user_service

logger = logging.getLogger(__name__)


class AppUser:
    """Custom user class for PostgreSQL users."""

    def __init__(self, user_data):
        self.user_data = user_data
        self.id = user_data.get('id')
        self.pk = self.id
        self.email = user_data.get('email') or ''
        self.first_name = user_data.get('first_name', '')
        self.last_name = user_data.get('last_name', '')
        self.is_active = user_data.get('is_active', True)
        self.is_staff = user_data.get('is_staff', False)
        self.is_authenticated = True
        self.is_anonymous = False
        self.date_joined = user_data.get('date_joined')
        self.profile = user_data.get('profile', {}) or {}
        self.active_organization_id = self.profile.get('active_organization_id')

    def get_username(self):
        return self.email

    @property
    def username(self):
        return self.email

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def get_short_name(self):
        return self.first_name

    def has_perm(self, perm, obj=None):
        return self.is_staff

    def has_module_perms(self, app_label):
        return self.is_staff


def user_from_token(validated_token) -> AppUser:
    user_id = validated_token.get('user_id')
    if not user_id:
        raise AuthenticationFailed('Token contains no user_id claim')

    user_data = get_user_service().get_user_by_id(user_id)
    if not user_data:
        raise AuthenticationFailed('User not found')

    if not user_data.get('is_active', True):
        raise AuthenticationFailed('User account is disabled')

    try:
        from apis.observability.context import set_request_identity
        set_request_identity(user_id, (user_data.get('profile') or {}).get('active_organization_id'))
    except Exception:
        pass

    return AppUser(user_data)


def authenticate_request(request) -> None:
    """Set ``request.user``/``request.auth`` from an ``Authorization: Bearer`` header.

    Same rules as SimpleJWT's JWTAuthentication: no header (or another scheme)
    leaves the request anonymous; a malformed or invalid token is a 401.
    """
    header = request.headers.get('authorization', '')
    if not header:
        return
    parts = header.split()
    if not parts or parts[0] != 'Bearer':
        return
    if len(parts) != 2:
        raise AuthenticationFailed('Authorization header must contain two space-delimited values')
    try:
        token = AccessToken.decode(parts[1])
    except TokenError as exc:
        raise AuthenticationFailed('Given token not valid for any token type') from exc
    request.user = user_from_token(token)
    request.auth = token
