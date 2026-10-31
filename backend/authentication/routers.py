"""Authentication & organization endpoints, mounted at ``/api/auth``.

Ported from the DRF views (authentication_views.py / organization_views.py)
with identical paths, methods, status codes and bodies. Organization and
prompt-override logic delegates to ``integrations.services``.
"""

from __future__ import annotations

import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends

from apis.config import settings
from apis.core.error_handlers import handle_service_errors
from apis.core.jwt_tokens import RefreshToken, refresh_token_for_user
from apis.core.request import ApiRequest, api_request
from apis.core.response import Response, StandardResponse
from apis.core.throttling import LoginRateThrottle
from apis.db import atomic

from .org_context import build_user_with_org_context
from .permissions import IsSuperAdmin, _get_role_from_user
from .schemas import (
    INVALID_INVITE_MESSAGE,
    is_valid_email,
    obtain_token_pair,
    refresh_access_token,
    validate_forgot_password_data,
    validate_register_data,
    validate_reset_password_data,
)
from .services import get_authentication_service

logger = logging.getLogger(__name__)

router = APIRouter()

# DRF: authenticated views (AppJWTAuthentication + IsAuthenticated).
_authenticated = api_request()
# DRF: NoAuthentication permission with the default JWT authenticator —
# anonymous allowed, an invalid token is still a 401.
_public = api_request(auth="optional")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _issue_token_pair(user_data):
    """Mint a fresh JWT pair carrying the (possibly updated) active org claim.
    Lets the org-switch endpoint hand the frontend a token that already
    reflects the new tenant — no separate /refresh round-trip needed."""
    refresh = refresh_token_for_user(user_data)
    return {'access': str(refresh.access_token), 'refresh': str(refresh)}


def _active_organization_id(request):
    profile = getattr(request.user, "profile", None)
    if isinstance(profile, dict):
        return profile.get("active_organization_id")
    return None


def _build_invite_url(request, token: str) -> str:
    base = os.getenv("FRONTEND_BASE_URL", "").rstrip("/")
    if not base:
        host = request.get_host()
        scheme = "https" if request.is_secure() else "http"
        base = f"{scheme}://{host}"
    return f"{base}/register?invite={token}"


def _send_invite_email(*, to_email: str, inviter_name: str, org_name: str, invite_url: str, role: str) -> None:
    """Reuse the same Azure Communication Email path the OTP flow uses."""
    from apis.infrastructure.email import EmailMultiAlternatives

    subject = f"{inviter_name} invited you to {org_name} on Saramsa"
    text_body = (
        f"{inviter_name} invited you to join {org_name} on Saramsa as {role}.\n\n"
        f"Open this link to accept:\n{invite_url}\n\n"
        "This invite expires in 7 days."
    )
    html_body = (
        f"<p>{inviter_name} invited you to join <strong>{org_name}</strong> on Saramsa "
        f"as <strong>{role}</strong>.</p>"
        f'<p><a href="{invite_url}">Accept invitation</a></p>'
        f"<p>This invite expires in 7 days.</p>"
    )
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", None)
    msg = EmailMultiAlternatives(subject=subject, body=text_body, from_email=from_email, to=[to_email])
    msg.attach_alternative(html_body, "text/html")
    msg.send(fail_silently=False)


# ---------------------------------------------------------------------------
# register/
# ---------------------------------------------------------------------------

@router.post("/register/")
@handle_service_errors
def register(request: ApiRequest = Depends(_public)):
    # Single generic message for every invite-related failure mode. Distinct
    # messages ("no token", "bad token", "expired", "wrong email", "email
    # already registered") would let an unauthenticated caller enumerate
    # registered emails, pending invites and live tokens. The real reason is
    # logged for admin debugging.
    invite_token = (request.data.get("invite_token") or "").strip()
    if not invite_token:
        logger.info("Registration rejected: missing invite token")
        return StandardResponse.validation_error(detail=INVALID_INVITE_MESSAGE, instance=request.path)

    validated = validate_register_data(request.data)

    auth_service = get_authentication_service()

    from integrations.services import get_organization_invite_service
    try:
        invite_data = get_organization_invite_service().get_by_token(invite_token)
    except ValueError:
        logger.info("Registration rejected: invite lookup failed")
        return StandardResponse.validation_error(detail=INVALID_INVITE_MESSAGE, instance=request.path)
    if invite_data["email"] != validated["email"].strip().lower():
        logger.info("Registration rejected: email does not match invite")
        return StandardResponse.validation_error(detail=INVALID_INVITE_MESSAGE, instance=request.path)

    # Atomic so a mid-flow accept_invite failure (race, expiry, revocation
    # between lookup and accept) rolls back the user row. Otherwise we'd leave
    # behind an account with no workspace, violating the invite-only invariant.
    try:
        with atomic():
            user_data = auth_service.create_user(
                email=validated['email'],
                password=validated['password'],
                first_name=validated.get('first_name', ''),
                last_name=validated.get('last_name', ''),
                # SECURITY: never trust a client-supplied role here. Public
                # registration always creates a plain "user".
                role="user",
            )
            accept_result = get_organization_invite_service().accept_invite(
                token=invite_token,
                user_id=str(user_data["id"]),
                user_email=user_data["email"],
            )
            auth_service.set_active_organization(str(user_data["id"]), accept_result["organization_id"])
    except ValueError as e:
        return StandardResponse.validation_error(detail=str(e), instance=request.path)

    # Generate JWT tokens for the newly created user
    token_data = obtain_token_pair(user_data['email'], validated['password'])

    return StandardResponse.created(
        data={
            "email": user_data['email'],
            "user_id": user_data['id'],
            "access": token_data['access'],
            "refresh": token_data['refresh'],
            "invited_to_organization_id": (invite_data or {}).get("organization", {}).get("id"),
        },
        message="User created successfully",
        instance=f"/api/auth/users/{user_data['id']}",
    )


# ---------------------------------------------------------------------------
# login/  logout/
# ---------------------------------------------------------------------------

# Caps to prevent DoS via huge payloads. RFC 5321 caps email at 254 chars.
# The password cap blocks the 10MB-password DoS flagged in the security audit.
MAX_EMAIL_LENGTH = 254
MAX_PASSWORD_LENGTH = 256


@router.post("/login/")
@handle_service_errors
def login(request: ApiRequest = Depends(api_request(auth="optional", throttles=[LoginRateThrottle]))):
    """Login endpoint. Per-IP rate limited by ``LoginRateThrottle`` (its own
    scope, so credential stuffing can't drain the global anon budget)."""
    email = request.data.get('email')
    password = request.data.get('password')

    if not email or not password:
        return StandardResponse.validation_error(
            detail="Email and password are required",
            errors=[
                {"field": "email", "message": "This field is required."} if not email else None,
                {"field": "password", "message": "This field is required."} if not password else None,
            ],
            instance=request.path,
        )

    # Length caps — applied BEFORE the bcrypt verification and DB lookup so
    # abusive requests get rejected cheaply.
    if not isinstance(email, str) or len(email) > MAX_EMAIL_LENGTH:
        return StandardResponse.validation_error(
            detail="Invalid email",
            errors=[{"field": "email", "message": "Email is too long or invalid."}],
            instance=request.path,
        )
    if not isinstance(password, str) or len(password) > MAX_PASSWORD_LENGTH:
        return StandardResponse.validation_error(
            detail="Invalid password",
            errors=[{"field": "password", "message": "Password is too long."}],
            instance=request.path,
        )

    # Email format validation. Deliberately the SAME "Invalid credentials" 401
    # as the wrong-password branch so the response leaks nothing.
    if not is_valid_email(email):
        return StandardResponse.unauthorized(detail="Invalid credentials", instance=request.path)

    auth_service = get_authentication_service()
    user_data = auth_service.get_user_by_email(email)

    if not user_data or not auth_service._verify_password(password, user_data.get('password', '')):
        return StandardResponse.unauthorized(detail="Invalid credentials", instance=request.path)

    if not user_data.get('is_active', True):
        return StandardResponse.unauthorized(detail="User account is disabled", instance=request.path)

    token_data = obtain_token_pair(email, password)

    return StandardResponse.success(data=token_data, message="Login successful")


@router.post("/logout/")
def logout(request: ApiRequest = Depends(_public)):
    """End the session server-side by revoking the refresh token.

    Idempotent: returns 200 even if the token is missing, expired, malformed
    or already revoked — logout must never block client-side cleanup. Closes
    the window where a user who never refreshed keeps a valid refresh token
    that could leak later.
    """
    refresh_token = request.data.get('refresh')
    if refresh_token:
        try:
            token = RefreshToken.decode(refresh_token)
            # Revoke via the cache deny-list; rejected on next refresh.
            from .token_denylist import deny_refresh_token
            deny_refresh_token(token)
        except Exception:
            # Token already invalid, malformed, or belongs to a deleted user.
            pass

    return StandardResponse.success(data={'logged_out': True}, message='Logged out')


# ---------------------------------------------------------------------------
# me/
# ---------------------------------------------------------------------------

@router.get("/me/")
def profile_me(request: ApiRequest = Depends(_authenticated)):
    auth_service = get_authentication_service()
    user_data = auth_service.get_user_by_id(str(request.user.id))

    if not user_data:
        return StandardResponse.not_found(detail="User not found", instance=request.path)

    public_user = build_user_with_org_context(user_data)

    return StandardResponse.success(
        data={
            **public_user,
            "user_id": request.user.id,
            "company_name": user_data.get('company_name'),
            "company_url": user_data.get('company_url'),
            "avatar_url": user_data.get('avatar_url'),
            "date_joined": user_data.get('date_joined'),
        },
        message="Profile retrieved successfully",
    )


@router.patch("/me/")
@handle_service_errors
def profile_me_update(request: ApiRequest = Depends(_authenticated)):
    """Update basic profile fields using service layer."""
    auth_service = get_authentication_service()
    user_doc = auth_service.get_user_by_id(str(request.user.id))

    if not user_doc:
        return StandardResponse.not_found(detail="User not found", instance=request.path)

    updatable = {"first_name", "last_name", "email", "company_name", "company_url", "avatar_url"}
    changed = False
    for key in updatable:
        if key in request.data:
            user_doc[key] = request.data.get(key, "")
            changed = True

    if changed:
        auth_service.update_user(user_doc['id'], user_doc)

    return StandardResponse.success(
        data={
            "email": user_doc.get('email'),
            "first_name": user_doc.get('first_name'),
            "last_name": user_doc.get('last_name'),
        },
        message="Profile updated successfully",
    )


# ---------------------------------------------------------------------------
# forgot-password/  reset-password/
# ---------------------------------------------------------------------------

@router.post("/forgot-password/")
def forgot_password(request: ApiRequest = Depends(_public)):
    """Generate and send password reset token"""
    email = validate_forgot_password_data(request.data)['email']

    try:
        auth_service = get_authentication_service()

        user_data = auth_service.get_user_by_email(email)
        if not user_data:
            # Don't reveal if email exists for security
            return StandardResponse.success(
                data={},
                message="If an account exists with this email, you will receive a password reset link.",
            )

        token = secrets.token_urlsafe(32)
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        auth_service.save_reset_token(email, token, expires_at)

        # Build reset link for frontend
        frontend_base = getattr(settings, "FRONTEND_BASE_URL", "").rstrip("/")
        if not frontend_base:
            frontend_base = settings.BACKEND_BASE_URL or request.build_absolute_uri("/")[:-1]
        reset_link = f"{frontend_base}/reset-password?token={token}"

        # Send email (log failures but do not reveal to client)
        email_sent = auth_service.send_password_reset_email(email, reset_link)
        if not email_sent:
            logger.warning("Failed to send password reset email")
        if settings.DEBUG:
            logger.debug("Generated password reset link (redacted)")

        return StandardResponse.success(
            data={
                # Only exposed in development
                "reset_link": reset_link if settings.DEBUG else None
            },
            message="If an account exists with this email, you will receive a password reset link.",
        )

    except Exception:
        logger.exception("Failed to process forgot-password request")
        return StandardResponse.internal_server_error(
            detail="Failed to process password reset request", instance=request.path
        )


@router.post("/reset-password/")
def reset_password(request: ApiRequest = Depends(_public)):
    """Reset password using token"""
    validated = validate_reset_password_data(request.data)
    token = validated['token']
    new_password = validated['new_password']

    try:
        auth_service = get_authentication_service()

        token_data = auth_service.get_reset_token(token)
        if not token_data:
            return StandardResponse.validation_error(
                detail="Invalid or expired reset token",
                errors=[{"field": "token", "message": "This token is invalid or has expired."}],
                instance=request.path,
            )

        if token_data.get('used', False):
            return StandardResponse.error(
                title="Token already used",
                detail="This reset link has already been used",
                status_code=400,
                error_type="token-already-used",
                instance=request.path,
            )

        expires_at = datetime.fromisoformat(token_data['expires_at'])
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires_at:
            return StandardResponse.error(
                title="Token expired",
                detail="This reset link has expired",
                status_code=400,
                error_type="token-expired",
                instance=request.path,
            )

        email = token_data['email']
        user_data = auth_service.get_user_by_email(email)
        if not user_data:
            return StandardResponse.not_found(detail="User not found", instance=request.path)

        auth_service.change_password(email, new_password)
        auth_service.mark_reset_token_used(token)

        return StandardResponse.success(data={}, message="Password has been reset successfully")

    except Exception:
        logger.exception("Failed to reset password")
        return StandardResponse.internal_server_error(detail="Failed to reset password", instance=request.path)


# ---------------------------------------------------------------------------
# refresh/
# ---------------------------------------------------------------------------

@router.post("/refresh/")
def token_refresh(request: ApiRequest = Depends(api_request(auth="none"))):
    """SimpleJWT TokenRefreshView semantics: no authentication, the
    validated payload ``{"access", "user"}`` is returned as-is (not wrapped
    in StandardResponse); validation failures are 400."""
    return Response(refresh_access_token(request.data), status=200)


# ---------------------------------------------------------------------------
# users/
# ---------------------------------------------------------------------------

@router.get("/users/")
@handle_service_errors
def user_list(request: ApiRequest = Depends(_authenticated)):
    """Get all users - admin only."""
    if _get_role_from_user(request.user) != "admin":
        return StandardResponse.error(
            title="Forbidden",
            detail="Only admins can list all users.",
            status_code=403,
            error_type="forbidden",
            instance=request.path,
        )

    users = get_authentication_service().get_all_users()
    for user in users:
        user.pop('password', None)

    return StandardResponse.success(
        data={"users": users, "count": len(users)},
        message="Users retrieved successfully",
    )


@router.get("/users/{user_id}/")
@handle_service_errors
def user_detail(user_id: str, request: ApiRequest = Depends(_authenticated)):
    """Get specific user by ID - restricted to own profile."""
    if str(user_id) != str(request.user.id):
        return StandardResponse.error(
            title="Forbidden",
            detail="You can only view your own profile.",
            status_code=403,
            error_type="forbidden",
            instance=request.path,
        )

    user_data = get_authentication_service().get_user_by_id(user_id)
    if not user_data:
        return StandardResponse.not_found(
            detail=f"User with ID '{user_id}' was not found", instance=request.path
        )

    if 'password' in user_data:
        del user_data['password']

    return StandardResponse.success(data=user_data, message="User retrieved successfully")


# ---------------------------------------------------------------------------
# organizations/
# ---------------------------------------------------------------------------

@router.get("/organizations/")
@handle_service_errors
def organizations_list(request: ApiRequest = Depends(_authenticated)):
    auth_service = get_authentication_service()
    user_data = auth_service.get_user_by_id(request.user.id)
    if not user_data:
        return StandardResponse.not_found(detail="User not found", instance=request.path)
    return StandardResponse.success(
        data=auth_service.get_organization_context(user_data),
        message="Organizations retrieved successfully",
    )


@router.post("/organizations/")
@handle_service_errors
def organizations_create(request: ApiRequest = Depends(_authenticated)):
    from integrations.services import get_organization_service

    name = (request.data.get("name") or "").strip()
    description = (request.data.get("description") or "").strip()
    if not name:
        return StandardResponse.validation_error(detail="Organization name is required.", instance=request.path)

    organization = get_organization_service().create_organization(
        name=name,
        description=description,
        created_by_user_id=str(request.user.id),
    )
    auth_service = get_authentication_service()
    auth_service.set_active_organization(str(request.user.id), organization["id"])
    context = auth_service.get_organization_context(auth_service.get_user_by_id(str(request.user.id)))
    return StandardResponse.created(
        data=context,
        message="Organization created successfully",
        instance=f"/api/auth/organizations/{organization['id']}",
    )


@router.post("/organizations/active/")
@handle_service_errors
def organizations_switch_active(request: ApiRequest = Depends(_authenticated)):
    organization_id = request.data.get("organization_id")
    if not organization_id:
        return StandardResponse.validation_error(detail="organization_id is required.", instance=request.path)

    auth_service = get_authentication_service()
    try:
        user_data = auth_service.set_active_organization(str(request.user.id), str(organization_id))
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)

    return StandardResponse.success(
        data={
            "user": build_user_with_org_context(user_data),
            **_issue_token_pair(user_data),
        },
        message="Active organization updated successfully",
    )


@router.patch("/organizations/current/")
@handle_service_errors
def organizations_current_update(request: ApiRequest = Depends(_authenticated)):
    """Rename / re-describe the caller's active workspace (admin/owner only,
    enforced in the service layer)."""
    from integrations.services import get_organization_service

    organization_id = _active_organization_id(request)
    if not organization_id:
        return StandardResponse.validation_error(detail="Active organization is required.", instance=request.path)
    name = request.data.get("name") if "name" in request.data else None
    description = request.data.get("description") if "description" in request.data else None
    try:
        updated = get_organization_service().update_organization(
            str(organization_id), str(request.user.id),
            name=name, description=description,
        )
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)

    # Echo the fresh user payload so the frontend's org switcher and navbar
    # pick up the new name without an extra /me round-trip.
    auth_service = get_authentication_service()
    return StandardResponse.success(
        data={
            "organization": updated,
            "user": build_user_with_org_context(auth_service.get_user_by_id(str(request.user.id))),
        },
        message="Workspace updated successfully",
    )


@router.delete("/organizations/current/")
@handle_service_errors
def organizations_current_delete(request: ApiRequest = Depends(_authenticated)):
    from integrations.services import get_organization_service

    organization_id = _active_organization_id(request)
    if not organization_id:
        return StandardResponse.validation_error(detail="Active organization is required.", instance=request.path)
    try:
        get_organization_service().delete_organization(str(organization_id), str(request.user.id))
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)

    # The user's active org was reassigned (or cleared) inside
    # delete_organization; mint a fresh JWT carrying the new claim.
    auth_service = get_authentication_service()
    user_data = auth_service.get_user_by_id(str(request.user.id))
    return StandardResponse.success(
        data={
            "user": build_user_with_org_context(user_data),
            **_issue_token_pair(user_data),
        },
        message="Workspace deleted successfully",
    )


@router.post("/organizations/transfer/")
@handle_service_errors
def organizations_transfer(request: ApiRequest = Depends(_authenticated)):
    """POST { new_owner_user_id } to hand the workspace to another member."""
    from integrations.services import get_organization_service

    organization_id = _active_organization_id(request)
    if not organization_id:
        return StandardResponse.validation_error(detail="Active organization is required.", instance=request.path)
    new_owner_user_id = (request.data.get("new_owner_user_id") or "").strip()
    if not new_owner_user_id:
        return StandardResponse.validation_error(detail="new_owner_user_id is required.", instance=request.path)
    try:
        result = get_organization_service().transfer_ownership(
            str(organization_id), str(request.user.id), new_owner_user_id,
        )
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)
    return StandardResponse.success(data=result, message="Workspace ownership transferred successfully")


@router.get("/organizations/members/")
@handle_service_errors
def organization_members_list(request: ApiRequest = Depends(_authenticated)):
    from integrations.services import get_organization_service

    organization_id = _active_organization_id(request)
    if not organization_id:
        return StandardResponse.validation_error(detail="Active organization is required.", instance=request.path)
    try:
        result = get_organization_service().list_members(str(organization_id), str(request.user.id))
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)
    return StandardResponse.success(data=result, message="Organization members retrieved successfully")


@router.post("/organizations/members/")
@handle_service_errors
def organization_members_add(request: ApiRequest = Depends(_authenticated)):
    from integrations.services import get_organization_service

    organization_id = _active_organization_id(request)
    if not organization_id:
        return StandardResponse.validation_error(detail="Active organization is required.", instance=request.path)
    email = (request.data.get("email") or "").strip() or None
    user_id = (request.data.get("user_id") or "").strip() or None
    role = (request.data.get("role") or "member").strip().lower()
    if not email and not user_id:
        return StandardResponse.validation_error(detail="email or user_id is required.", instance=request.path)
    try:
        result = get_organization_service().add_member(
            str(organization_id),
            str(request.user.id),
            email=email,
            user_id=user_id,
            role=role,
        )
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)
    return StandardResponse.success(data=result, message="Organization member updated successfully")


@router.delete("/organizations/members/")
@handle_service_errors
def organization_members_remove(request: ApiRequest = Depends(_authenticated)):
    from integrations.services import get_organization_service

    organization_id = _active_organization_id(request)
    if not organization_id:
        return StandardResponse.validation_error(detail="Active organization is required.", instance=request.path)
    user_id = (request.data.get("user_id") or request.query_params.get("user_id") or "").strip()
    if not user_id:
        return StandardResponse.validation_error(detail="user_id is required.", instance=request.path)
    try:
        result = get_organization_service().remove_member(
            str(organization_id), str(request.user.id), str(user_id)
        )
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)
    return StandardResponse.success(data=result, message="Organization member removed successfully")


@router.get("/organizations/invites/")
@handle_service_errors
def organization_invites_list(request: ApiRequest = Depends(_authenticated)):
    from integrations.services import get_organization_invite_service

    organization_id = _active_organization_id(request)
    if not organization_id:
        return StandardResponse.validation_error(detail="Active organization is required.", instance=request.path)
    try:
        invites = get_organization_invite_service().list_pending(str(organization_id), str(request.user.id))
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)
    return StandardResponse.success(data={"invites": invites}, message="Pending invites retrieved successfully")


@router.post("/organizations/invites/")
@handle_service_errors
def organization_invites_create(request: ApiRequest = Depends(_authenticated)):
    from integrations.services import get_organization_invite_service

    organization_id = _active_organization_id(request)
    if not organization_id:
        return StandardResponse.validation_error(detail="Active organization is required.", instance=request.path)
    email = (request.data.get("email") or "").strip()
    role = (request.data.get("role") or "member").strip().lower()
    try:
        invite = get_organization_invite_service().create_invite(
            organization_id=str(organization_id),
            actor_user_id=str(request.user.id),
            email=email,
            role=role,
        )
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)

    # Best-effort email send: never fail the request on delivery problems —
    # the invite link is also returned so the inviter can copy/paste it.
    invite_url = _build_invite_url(request, invite["token"])
    invite["invite_url"] = invite_url
    try:
        auth_service = get_authentication_service()
        org_name = (invite.get("organization") or {}).get("name") or "your team"
        inviter = auth_service.get_user_by_id(str(request.user.id)) or {}
        inviter_name = (
            f"{inviter.get('first_name','')} {inviter.get('last_name','')}".strip()
            or inviter.get("email") or "A teammate"
        )
        _send_invite_email(
            to_email=invite["email"],
            inviter_name=inviter_name,
            org_name=org_name,
            invite_url=invite_url,
            role=invite["role"],
        )
        invite["email_sent"] = True
    except Exception as exc:
        logger.warning(
            "Invite email failed for %s (org=%s) — falling back to copy/paste URL %s. Error: %s",
            invite["email"], invite.get("organization_id"), invite_url, exc,
        )
        invite["email_sent"] = False
        invite["email_error"] = str(exc)

    return StandardResponse.success(data=invite, message="Invitation sent successfully")


@router.delete("/organizations/invites/")
@handle_service_errors
def organization_invites_revoke(request: ApiRequest = Depends(_authenticated)):
    from integrations.services import get_organization_invite_service

    invite_id = (request.data.get("invite_id") or request.query_params.get("invite_id") or "").strip()
    if not invite_id:
        return StandardResponse.validation_error(detail="invite_id is required.", instance=request.path)
    try:
        get_organization_invite_service().revoke_invite(invite_id, str(request.user.id))
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)
    return StandardResponse.success(data={}, message="Invite revoked successfully")


# ---------------------------------------------------------------------------
# invites/<token>/
# ---------------------------------------------------------------------------

@router.get("/invites/{token}/")
@handle_service_errors
def invite_lookup(token: str, request: ApiRequest = Depends(api_request(auth="none"))):
    """Public: lets the signup page show the invitee which workspace they're
    joining before they create an account."""
    from integrations.services import get_organization_invite_service

    try:
        invite = get_organization_invite_service().get_by_token(token)
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)
    return StandardResponse.success(data=invite, message="Invite retrieved successfully")


@router.post("/invites/{token}/accept/")
@handle_service_errors
def invite_accept(token: str, request: ApiRequest = Depends(_authenticated)):
    """Logged-in user accepts an invite. A fresh JWT pair is minted so the new
    active org claim travels with the response."""
    from integrations.services import get_organization_invite_service

    auth_service = get_authentication_service()
    user_data = auth_service.get_user_by_id(str(request.user.id))
    if not user_data:
        return StandardResponse.not_found(detail="User not found", instance=request.path)
    try:
        result = get_organization_invite_service().accept_invite(
            token=token,
            user_id=str(request.user.id),
            user_email=user_data.get("email") or "",
        )
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)

    # Switch the user into the workspace they just joined. If that fails
    # (rare — they're already a confirmed member), log it and keep whatever
    # active org they had before.
    try:
        user_data = auth_service.set_active_organization(str(request.user.id), result["organization_id"])
    except Exception:
        logger.exception(
            "Invite accepted but set_active_organization failed for user_id=%s org_id=%s — "
            "user will need to switch manually via the navbar.",
            request.user.id, result["organization_id"],
        )
        user_data = auth_service.get_user_by_id(str(request.user.id))

    return StandardResponse.success(
        data={
            "user": build_user_with_org_context(user_data),
            "organization_id": result["organization_id"],
            **_issue_token_pair(user_data),
        },
        message="Invitation accepted successfully",
    )


# ---------------------------------------------------------------------------
# admin/prompts/  (superadmin only)
# ---------------------------------------------------------------------------

_superadmin = api_request(permissions=[IsSuperAdmin])


@router.get("/admin/prompts/")
@handle_service_errors
def admin_prompts_list(request: ApiRequest = Depends(_superadmin)):
    from integrations.services import get_prompt_override_service

    organization_id = request.query_params.get("organization_id")
    return StandardResponse.success(
        data=get_prompt_override_service().list_admin_prompt_data(organization_id=organization_id),
        message="Prompt settings retrieved successfully",
    )


@router.post("/admin/prompts/")
@handle_service_errors
def admin_prompts_upsert(request: ApiRequest = Depends(_superadmin)):
    from integrations.services import get_prompt_override_service

    scope = (request.data.get("scope") or "").strip().lower()
    prompt_type = (request.data.get("prompt_type") or "").strip()
    content = request.data.get("content") or ""
    organization_id = (request.data.get("organization_id") or "").strip() or None
    try:
        saved = get_prompt_override_service().upsert_prompt(
            scope=scope,
            prompt_type=prompt_type,
            content=content,
            updated_by_user_id=str(request.user.id),
            organization_id=organization_id,
        )
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)
    return StandardResponse.success(data=saved, message="Prompt settings updated successfully")


@router.delete("/admin/prompts/")
@handle_service_errors
def admin_prompts_delete(request: ApiRequest = Depends(_superadmin)):
    from integrations.services import get_prompt_override_service

    scope = (request.data.get("scope") or request.query_params.get("scope") or "").strip().lower()
    prompt_type = (request.data.get("prompt_type") or request.query_params.get("prompt_type") or "").strip()
    organization_id = (
        request.data.get("organization_id")
        or request.query_params.get("organization_id")
        or ""
    ).strip() or None
    try:
        deleted = get_prompt_override_service().delete_prompt(
            scope=scope, prompt_type=prompt_type, organization_id=organization_id
        )
    except ValueError as exc:
        return StandardResponse.validation_error(detail=str(exc), instance=request.path)
    if not deleted:
        return StandardResponse.not_found(detail="Prompt override not found.", instance=request.path)
    return StandardResponse.success(data={}, message="Prompt override removed successfully")
