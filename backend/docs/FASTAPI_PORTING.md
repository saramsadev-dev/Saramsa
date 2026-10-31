# Django → FastAPI + SQLAlchemy porting guide

The backend is moving from Django/DRF to **FastAPI + SQLAlchemy 2.0**, keeping
**Celery**. The goal is a behaviour-identical API: same paths (trailing slashes
included), methods, status codes and JSON bodies, so the Next.js frontend works
unchanged. The database schema does not change.

Django is **not installed** in `backend/.venv`; any leftover Django/DRF import
fails at import time.

## What already exists (do not rewrite; use it)

| Concern | Module | Notes |
|---|---|---|
| Settings | `apis/config.py` → `from apis.config import settings` | Same UPPER_CASE names as the old Django settings. |
| DB | `apis/db.py` | `Base`, `utcnow()`, `session_scope()`, `atomic()`. |
| Models | `<app>/models.py` | SQLAlchemy, generated from the Django models; identical tables/columns/indexes. |
| Request | `apis/core/request.py` | `api_request(...)` dependency → `ApiRequest` (`.data`, `.query_params`, `.FILES`, `.user`, `.META`, `.path`, `.method`). |
| Responses | `apis/core/response.py` | `StandardResponse` (same shapes as before) and `Response(data, status=...)`, a JSONResponse with DRF's datetime/Decimal encoding and a mutable `.data`. |
| Errors | `apis/core/exceptions.py` | DRF-named exceptions: `ValidationError`, `NotAuthenticated`, `AuthenticationFailed`, `PermissionDenied`, `NotFound`, `ParseError`, `Throttled`. Raise them anywhere; handlers render the same RFC 7807 body. |
| Error decorator | `apis/core/error_handlers.py` | `handle_service_errors` works on sync and async functions. `DjangoValidationError` still exists for old `except` clauses. |
| Auth | `authentication/authentication.py` | `AppUser`, `authenticate_request`. JWTs are wire-compatible with the old SimpleJWT tokens. |
| JWT | `apis/core/jwt_tokens.py` | `RefreshToken`, `AccessToken`, `TokenError`, `refresh_token_for_user(user_data)`, `tokens_for_user(user_data)`. `RefreshToken.decode(raw)` replaces `RefreshToken(raw)`; `str(token)` encodes. |
| Passwords | `apis/core/passwords.py` | `make_password`, `check_password` (Django-format hashes). |
| Permissions | `authentication/permissions.py` | Same classes (`IsProjectViewer/Editor/Admin/Owner`, `IsAdmin`, `IsSuperAdmin`, `IsAuthenticated`, `AllowAny`, ...), DRF shape `has_permission(request, view)`; `view.kwargs` = path params. |
| Throttles | `apis/core/throttling.py` | `UserRateThrottle`, `AnonRateThrottle`, `AnalysisRateThrottle`, `UploadRateThrottle`, `WorkItemGenerationThrottle`, `LoginRateThrottle`. |
| Email | `apis/infrastructure/email.py` | `EmailMultiAlternatives`, `send_mail`; tests read `outbox`. |
| Storage | `apis/infrastructure/storage_service.py` | Already ported to SQLAlchemy. |
| Celery | `apis/infrastructure/celery.py` | `app`; tasks keep using `@shared_task`. Eager in tests. |
| Tests | `conftest.py`, `tests/client.py`, `tests/base.py`, `tests/factories.py` | Real Postgres; tables truncated after each test. |

## Views → routers

Each app has `<app>/routers.py` exporting `router` (mounted at the app's old URL
prefix) and, for `feedback_analysis` and `work_items`, `insights_router`
(mounted at `/api/insights`). Mounting is done in `apis/main.py`.

```python
from fastapi import APIRouter, Depends
from apis.core.request import ApiRequest, api_request
from apis.core.response import StandardResponse
from authentication.permissions import IsProjectEditor

router = APIRouter()

@router.post("/projects/{project_id}/sync/")
def sync_now(project_id: str,
             request: ApiRequest = Depends(api_request(permissions=[IsProjectEditor]))):
    ...
    return StandardResponse.success(data=..., message="...")
```

Rules:

* **Keep every URL exactly** as in the old `urls.py` (including the trailing
  slash) and keep the URL order: register routes in the same order as
  `urlpatterns`, because the first matching path wins.
* `<str:x>` → `{x}`; `<int:x>` → `{x}` with `x: int`; `<uuid:x>` → `{x}` with `x: uuid.UUID`.
* One function per (path, method). For a class-based view with `get`/`post`/...,
  write one route per method. Keeping the view class and delegating is fine
  (`return MyView().get(request, **path_params)`) if that keeps the port
  faithful and small; drop the DRF base class.
* `api_request()` options:
  * `auth="required"` (default, DRF `IsAuthenticated`), `"optional"` (DRF
    `AllowAny`: anonymous allowed, invalid token still 401), `"none"`
    (ignore the Authorization header; e.g. webhooks).
  * `permissions=[...]` — the view's old `permission_classes` minus `IsAuthenticated`.
  * `throttles=[...]` — the view's old `throttle_classes`; omit for the defaults.
* Request data: `request.data` (dict for JSON; QueryDict with `.getlist` for
  forms), `request.query_params`, `request.FILES["file"]` (Django-like
  `UploadedFile`: `.name`, `.size`, `.content_type`, `.read()`, `.chunks()`).
* Response: return `StandardResponse.*`, `Response(data, status=...)`, or any
  Starlette response (`StreamingResponse`, `RedirectResponse`, `HTMLResponse`).
  Don't return bare dicts (FastAPI would use its own encoder).
* Sync `def` handlers are the default (they run in a thread pool; the
  services are synchronous). Use `async def` only when the body awaits.
* DRF serializers become Pydantic models or plain validation functions; raise
  `ValidationError({"field": ["message"]})` to get the same 400 body.
* `status.HTTP_...` constants: `from starlette import status`.
* `request.user.id`, `.profile`, `.is_staff`, `.active_organization_id` work as before.
* OAuth/HTML redirect views: `from fastapi.responses import RedirectResponse, HTMLResponse`.

## ORM → SQLAlchemy

Every DB access runs in a short session, which reproduces Django's autocommit:

```python
from sqlalchemy import select, update, delete, func
from apis.db import session_scope, atomic, utcnow

with session_scope() as s:                       # commit on exit, rollback on error
    obj = s.get(Project, project_id)             # Model.objects.filter(pk=..).first()
    rows = s.scalars(select(Project).where(Project.organization_id == org_id)
                     .order_by(Project.created_at.desc())).all()
    s.add(Project(id=..., name=...))             # Model.objects.create(...)
    s.execute(delete(Project).where(...))        # qs.delete()  (returns .rowcount)
    s.execute(update(Project).where(...).values(status="x"))   # qs.update(...)
```

| Django | SQLAlchemy |
|---|---|
| `timezone.now()` | `utcnow()` |
| `transaction.atomic()` | `with atomic() as s:` (nested → SAVEPOINT); `session_scope()` inside joins it |
| `select_for_update()` | `select(...).with_for_update()` inside `atomic()` |
| `Model.objects.get(...)` raising `DoesNotExist` | `s.scalars(...).one()` / check for `None`; catch `sqlalchemy.exc.NoResultFound` |
| `get_or_create` / `update_or_create` | select-then-insert inside `atomic()`; for races use `sqlalchemy.dialects.postgresql.insert(...).on_conflict_do_nothing()` |
| `IntegrityError` | `sqlalchemy.exc.IntegrityError` |
| `Q(a) \| Q(b)` | `or_(...)`; `~Q` → `not_(...)` |
| `field__in`, `__gt`, `__icontains`, `__isnull` | `.in_()`, `>`, `.ilike(f"%{x}%")`, `.is_(None)` |
| `aggregate(Max/Sum/Count)` | `s.scalar(select(func.max(col)).where(...))` |
| `values_list("id", flat=True)` | `s.scalars(select(Model.id).where(...)).all()` |
| `qs.exists()` | `s.scalar(select(select(Model.id).where(...).exists()))` |
| `bulk_create(objs, ignore_conflicts=True)` | `s.execute(pg_insert(Model).values(rows).on_conflict_do_nothing())` (fill column defaults yourself; see `_with_column_defaults` in storage_service) |
| `obj.save(update_fields=[...])` | mutate inside `session_scope()`; `updated_at` is **not** auto-updated (it wasn't in Django either) |
| `obj.refresh_from_db()` | `s.refresh(obj)` or re-select |
| `model_to_dict(obj)` | build the dict explicitly from the same fields |
| Ordering default `Meta.ordering` | add `.order_by(...)` explicitly where results were ordered implicitly (e.g. `WorkItemCandidate` → `-created_at`) |
| `related_name` reverse accessors | relationships exist on the models (`org.memberships`, `story.candidates`, ...), but load them **inside** the session (`selectinload`) — objects are detached after the scope closes. Prefer explicit queries. |

* Attribute renames: the JSON column `metadata` is `metadata_` on the models
  (`Organization`, `Project`, `IntegrationAccount`, ...) because `metadata` is
  reserved by SQLAlchemy. Columns with `db_column` keep the Django attribute
  name (`Organization.created_by_id`, `PromptOverride.updated_by_id`).
* Non-null string columns default to `''` and JSON columns to `{}`/`[]`, as in Django.
* FK `ON DELETE CASCADE / SET NULL` is now enforced by the database (Django
  emulated it in Python), so `delete(Parent)` removes children.
* `Analysis`/`Insight` still auto-assign `display_number` on insert (mapper event).
* Return plain dicts / primitives from repositories where the Django code did;
  if you return ORM objects, make sure every attribute the caller reads is loaded
  before the session closes (`expire_on_commit=False` keeps column values).

## Management commands

`<app>/management/commands/x.py` → a function in `<app>/commands.py`, wired
into the CLI in `apis/cli.py` (Typer): `python -m apis.cli <command> [args]`.
Keep the arguments and output.

## Tests

* Run: `cd backend && TEST_DATABASE_URL=postgresql://saramsa:saramsa@localhost:55432/<your_db> .venv/Scripts/python.exe -m pytest <paths> -q -p no:cacheprovider`
  Use **your own database name** (given in your task) so parallel runs don't truncate each other's tables.
* `django.test.TestCase` / `SimpleTestCase` → `tests.base.DBTestCase` /
  `unittest.TestCase`; pytest-style functions get the `api_client` fixture.
* `APIClient` → `self.client` (`tests.client.ApiTestClient`): `force_authenticate(user)`,
  `.post(url, data, format="json")`, `resp.data`.
* `APIRequestFactory` + `force_authenticate` + `view(request)` → go through the
  HTTP client instead.
* `Model.objects.create(...)` in tests → `tests.factories.create(Model, ...)`;
  `.get/.filter/.count` → `factories.get/filter_/count`.
* `override_settings(X=...)` → `monkeypatch.setattr(settings, "X", ...)` (pytest)
  or `unittest.mock.patch.object(settings, "X", ...)`.
* `mail.outbox` → `apis.infrastructure.email.outbox`.
* `reverse("name")` → the literal path.
* Keep every test's intent and assertions. Don't delete or weaken a test to make
  it pass; if a test asserted Django-specific internals (e.g. migration
  contents), replace it with the equivalent check on the new code and say so.
* Old Django migrations are deleted; tests that imported migration modules
  must be rewritten against the behaviour they protected.
