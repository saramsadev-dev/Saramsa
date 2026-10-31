"""Request validation and token issuance for the authentication endpoints.

Replaces the old DRF serializers. The validators reproduce DRF's field rules
(CharField/EmailField: required, null, blank, trim, min/max length) and its
error messages, so a failed validation raises ``ValidationError`` with the same
``{"field": ["message"]}`` detail and therefore the same 400 body.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any, Dict, Optional

from apis.core.exceptions import ValidationError
from apis.core.jwt_tokens import RefreshToken, TokenError, refresh_token_for_user

from .services import get_user_service

# ---------------------------------------------------------------------------
# Email validation (port of Django 4.2's EmailValidator)
# ---------------------------------------------------------------------------

_USER_REGEX = re.compile(
    r"(^[-!#$%&'*+/=?^_`{}|~0-9A-Z]+(\.[-!#$%&'*+/=?^_`{}|~0-9A-Z]+)*\Z"  # dot-atom
    r'|^"([\001-\010\013\014\016-\037!#-\[\]-\177]|\\[\001-\011\013\014\016-\177])*"\Z)',  # quoted-string
    re.IGNORECASE,
)
_DOMAIN_REGEX = re.compile(
    # max length for domain name labels is 63 characters per RFC 1034
    r"((?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+)(?:[A-Z0-9-]{2,63}(?<!-))\Z",
    re.IGNORECASE,
)
_LITERAL_REGEX = re.compile(r"\[([A-F0-9:.]+)\]\Z", re.IGNORECASE)
_DOMAIN_ALLOWLIST = ("localhost",)


def _validate_domain_part(domain_part: str) -> bool:
    if _DOMAIN_REGEX.match(domain_part):
        return True
    literal_match = _LITERAL_REGEX.match(domain_part)
    if literal_match:
        try:
            ipaddress.ip_address(literal_match[1])
            return True
        except ValueError:
            return False
    return False


def is_valid_email(value: Any) -> bool:
    """Same acceptance rules as ``django.core.validators.validate_email``."""
    if not value or not isinstance(value, str) or "@" not in value or len(value) > 320:
        return False
    user_part, domain_part = value.rsplit("@", 1)
    if not _USER_REGEX.match(user_part):
        return False
    if domain_part in _DOMAIN_ALLOWLIST or _validate_domain_part(domain_part):
        return True
    # Try for a possible IDN domain part.
    try:
        domain_part = domain_part.encode("idna").decode("ascii")
    except UnicodeError:
        return False
    return _validate_domain_part(domain_part)


# ---------------------------------------------------------------------------
# DRF-style field validation
# ---------------------------------------------------------------------------

_MISSING = object()


def _char_field(
    data: Dict[str, Any],
    name: str,
    errors: Dict[str, list],
    *,
    required: bool = True,
    allow_blank: bool = False,
    min_length: Optional[int] = None,
    max_length: Optional[int] = None,
    email: bool = False,
):
    """Validate one CharField/EmailField the way DRF did; returns the cleaned
    value, ``_MISSING`` when absent and optional, or None on error."""
    value = data.get(name, _MISSING) if isinstance(data, dict) else _MISSING
    if value is _MISSING:
        if required:
            errors[name] = ["This field is required."]
        return _MISSING
    if value is None:
        errors[name] = ["This field may not be null."]
        return None
    if value == "" or str(value).strip() == "":
        if not allow_blank:
            errors[name] = ["This field may not be blank."]
            return None
        return ""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        errors[name] = ["Not a valid string."]
        return None
    value = str(value).strip()
    messages = []
    if max_length is not None and len(value) > max_length:
        messages.append(f"Ensure this field has no more than {max_length} characters.")
    if min_length is not None and len(value) < min_length:
        messages.append(f"Ensure this field has at least {min_length} characters.")
    if email and not is_valid_email(value):
        messages.append("Enter a valid email address.")
    if messages:
        errors[name] = messages
        return None
    return value


def _require_dict(data: Any) -> None:
    if not isinstance(data, dict):
        raise ValidationError({
            "non_field_errors": [f"Invalid data. Expected a dictionary, but got {type(data).__name__}."]
        })


INVALID_INVITE_MESSAGE = "Invalid invitation. Please request a new invite from your workspace admin."


def validate_register_data(data: Any) -> Dict[str, Any]:
    """Old ``AppUserRegisterSerializer``. ``role`` is read-only and never taken
    from the input (a self-supplied role="admin" would be privilege escalation).

    An already-registered email is rejected with the same generic message the
    register view uses for bad invite tokens, so the response can't be used to
    enumerate registered emails.
    """
    _require_dict(data)
    errors: Dict[str, list] = {}
    validated: Dict[str, Any] = {}
    email = _char_field(data, "email", errors, email=True)
    if email is not None and email is not _MISSING:
        if get_user_service().get_user_by_email(email):
            errors["email"] = [INVALID_INVITE_MESSAGE]
        else:
            validated["email"] = email
    for name in ("password", "confirmPassword"):
        value = _char_field(data, name, errors, min_length=6)
        if value is not None and value is not _MISSING:
            validated[name] = value
    for name in ("first_name", "last_name"):
        value = _char_field(data, name, errors, required=False, allow_blank=True, max_length=30)
        if value is not None and value is not _MISSING:
            validated[name] = value
    if errors:
        raise ValidationError(errors)
    if validated["password"] != validated["confirmPassword"]:
        raise ValidationError({"confirmPassword": ["Passwords don't match"]})
    return validated


def validate_forgot_password_data(data: Any) -> Dict[str, Any]:
    """Old ``ForgotPasswordSerializer``."""
    _require_dict(data)
    errors: Dict[str, list] = {}
    email = _char_field(data, "email", errors, email=True)
    if errors:
        raise ValidationError(errors)
    return {"email": email}


def validate_reset_password_data(data: Any) -> Dict[str, Any]:
    """Old ``ResetPasswordSerializer``."""
    _require_dict(data)
    errors: Dict[str, list] = {}
    validated = {
        "token": _char_field(data, "token", errors),
        "new_password": _char_field(data, "new_password", errors, min_length=6),
        "confirm_password": _char_field(data, "confirm_password", errors, min_length=6),
    }
    if errors:
        raise ValidationError(errors)
    if validated["new_password"] != validated["confirm_password"]:
        raise ValidationError({"confirm_password": ["Passwords don't match"]})
    return validated


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

def _non_field_error(message: str) -> ValidationError:
    return ValidationError({"non_field_errors": [message]})


def obtain_token_pair(email: Any, password: Any) -> Dict[str, Any]:
    """Old ``AppTokenObtainPairSerializer.validate``: verify the credentials and
    return ``{"access", "refresh", "user"}``."""
    if not email or not password:
        raise _non_field_error("Email and password are required")

    user_service = get_user_service()
    user_data = user_service.get_user_by_email(email)
    if not user_data:
        raise _non_field_error("Invalid credentials")

    if not user_service._verify_password(password, user_data.get('password', '')):
        raise _non_field_error("Invalid credentials")

    if not user_data.get('is_active', True):
        raise _non_field_error("User account is disabled")

    from .org_context import build_user_with_org_context

    refresh = refresh_token_for_user(user_data)
    return {
        'access': str(refresh.access_token),
        'refresh': str(refresh),
        'user': build_user_with_org_context(user_data),
    }


def refresh_access_token(data: Any) -> Dict[str, Any]:
    """Old ``AppTokenRefreshSerializer.validate``: validate the refresh token,
    reject revoked ones, revoke it (rotation) and return ``{"access", "user"}``."""
    _require_dict(data)
    errors: Dict[str, list] = {}
    raw = _char_field(data, "refresh", errors)
    if errors:
        raise ValidationError(errors)

    try:
        old_refresh = RefreshToken.decode(raw)
    except TokenError:
        raise _non_field_error("Invalid or expired refresh token")

    # Reject tokens revoked via logout/rotation (cache deny-list).
    from .token_denylist import deny_refresh_token, is_refresh_token_denied
    if is_refresh_token_denied(old_refresh):
        raise _non_field_error("Invalid or expired refresh token")

    user_id = old_refresh.get('user_id')
    if not user_id:
        raise _non_field_error("Invalid refresh token")

    user_service = get_user_service()
    user_data = user_service.get_user_by_id(user_id)
    if not user_data:
        raise _non_field_error("User not found")

    if not user_data.get('is_active', True):
        raise _non_field_error("User account is disabled")

    # Rotation: revoke the old refresh token so it can't be reused.
    deny_refresh_token(old_refresh)

    from .org_context import build_user_with_org_context

    new_refresh = refresh_token_for_user(user_data)
    return {
        'access': str(new_refresh.access_token),
        'user': build_user_with_org_context(user_data),
    }
