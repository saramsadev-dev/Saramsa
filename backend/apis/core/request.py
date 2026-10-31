"""Per-request context for route handlers.

``api_request(...)`` is the one dependency every route uses. It parses the body
the way DRF did (JSON, form and multipart; ``request.data`` / ``request.FILES``),
authenticates the bearer token, runs the throttles and the permission classes,
and hands the handler an ``ApiRequest``:

    @router.post("/projects/{project_id}/sync/")
    def sync_now(project_id: str,
                 request: ApiRequest = Depends(api_request(permissions=[IsProjectEditor]))):
        ...

Permission classes keep the DRF shape ``has_permission(request, view)``; path
parameters are exposed as ``view.kwargs``.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Type

from fastapi import Request
from starlette.datastructures import UploadFile

from apis.config import settings

from .exceptions import NotAuthenticated, ParseError, PermissionDenied, ValidationError

logger = logging.getLogger(__name__)


class QueryDict(dict):
    """Dict of first values with Django's ``getlist``."""

    def __init__(self, items: Iterable[tuple[str, Any]] = ()):
        self._lists: Dict[str, List[Any]] = {}
        for key, value in items:
            self._lists.setdefault(key, []).append(value)
        super().__init__({k: v[-1] for k, v in self._lists.items()})

    def getlist(self, key: str, default: Optional[list] = None) -> list:
        return list(self._lists.get(key, default if default is not None else []))

    def lists(self):
        return self._lists.items()

    def dict(self) -> dict:
        return dict(self)


class UploadedFile:
    """Synchronous, Django-``UploadedFile``-shaped wrapper over Starlette's UploadFile."""

    def __init__(self, upload: UploadFile):
        self._upload = upload
        self.file = upload.file
        self.name = upload.filename or ""
        self.content_type = upload.content_type or "application/octet-stream"
        self.file.seek(0, 2)
        self.size = self.file.tell()
        self.file.seek(0)

    def read(self, size: int = -1) -> bytes:
        return self.file.read(size)

    def seek(self, offset: int, whence: int = 0) -> int:
        return self.file.seek(offset, whence)

    def tell(self) -> int:
        return self.file.tell()

    def seekable(self) -> bool:  # zipfile / pypdf probe this (SpooledTemporaryFile lacks it on 3.10)
        return True

    def chunks(self, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        self.file.seek(0)
        while True:
            data = self.file.read(chunk_size)
            if not data:
                break
            yield data

    def __iter__(self):
        self.file.seek(0)
        return iter(self.file)


class _View:
    """Stand-in for the DRF view passed to permission/throttle classes."""

    def __init__(self, kwargs: Dict[str, Any], name: str):
        self.kwargs = kwargs
        self.__name__ = name


class ApiRequest:
    def __init__(self, raw: Request, data: Any, files: Dict[str, UploadedFile], file_lists: Dict[str, List[UploadedFile]]):
        self.raw = raw
        self.method = raw.method
        self.path = raw.url.path
        self.headers = raw.headers
        self.query_params = QueryDict(raw.query_params.multi_items())
        self.GET = self.query_params
        self._data = data
        self.FILES = _Files(files, file_lists)
        self.COOKIES = dict(raw.cookies)
        self.user: Any = AnonymousUser()
        self.auth: Optional[dict] = None
        self.path_params = dict(raw.path_params)
        client = raw.client.host if raw.client else ""
        meta = {"REMOTE_ADDR": client, "REQUEST_METHOD": raw.method, "PATH_INFO": raw.url.path,
                "QUERY_STRING": raw.url.query}
        for key, value in raw.headers.items():
            meta["HTTP_" + key.upper().replace("-", "_")] = value
        if "content-type" in raw.headers:
            meta["CONTENT_TYPE"] = raw.headers["content-type"]
        self.META = meta

    @property
    def data(self) -> Any:
        """Parsed body. JSON is parsed on first access, like DRF: a malformed
        body only fails (400) for handlers or permissions that read it."""
        if isinstance(self._data, _LazyJSON):
            self._data = self._data.parse()
        return self._data

    @data.setter
    def data(self, value: Any) -> None:
        self._data = value

    def build_absolute_uri(self, location: Optional[str] = None) -> str:
        base = str(self.raw.base_url).rstrip("/")
        if location is None:
            return str(self.raw.url)
        return location if location.startswith("http") else f"{base}{location}"

    def get_host(self) -> str:
        return self.raw.headers.get("host", "")

    def is_secure(self) -> bool:
        return self.raw.url.scheme == "https" or self.raw.headers.get("x-forwarded-proto") == "https"


class _Files(dict):
    def __init__(self, files: Dict[str, UploadedFile], lists: Dict[str, List[UploadedFile]]):
        super().__init__(files)
        self._lists = lists

    def getlist(self, key: str) -> List[UploadedFile]:
        return list(self._lists.get(key, []))


class _LazyJSON:
    def __init__(self, body: bytes, content_type: str):
        self.body = body
        self.content_type = content_type

    def parse(self) -> Any:
        try:
            return json.loads(self.body)
        except ValueError as exc:
            if self.content_type == "":
                return {}
            raise ParseError(f"JSON parse error - {exc}") from exc


class AnonymousUser:
    id = None
    pk = None
    is_authenticated = False
    is_anonymous = True
    is_staff = False
    is_active = False
    profile: dict = {}


async def _parse_body(raw: Request):
    """Return (data, files, file_lists) like DRF's JSON/Form/MultiPart parsers."""
    if raw.method in ("GET", "HEAD", "OPTIONS", "DELETE") and not raw.headers.get("content-length"):
        return {}, {}, {}
    content_type = raw.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type in ("multipart/form-data", "application/x-www-form-urlencoded"):
        form = await raw.form(max_part_size=max(settings.FILE_UPLOAD_MAX_MEMORY_SIZE, 50 * 1024 * 1024))
        fields: List[tuple[str, Any]] = []
        files: Dict[str, UploadedFile] = {}
        file_lists: Dict[str, List[UploadedFile]] = {}
        for key, value in form.multi_items():
            if isinstance(value, UploadFile):
                wrapped = UploadedFile(value)
                files[key] = wrapped
                file_lists.setdefault(key, []).append(wrapped)
            else:
                fields.append((key, value))
        return QueryDict(fields), files, file_lists
    body = await raw.body()
    if not body:
        return {}, {}, {}
    if len(body) > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
        raise ParseError("Request body exceeded settings.DATA_UPLOAD_MAX_MEMORY_SIZE.")
    if content_type in ("application/json", "") or content_type.endswith("+json"):
        return _LazyJSON(body, content_type), {}, {}
    return {}, {}, {}


def api_request(
    *,
    auth: str = "required",
    permissions: Sequence[Type] = (),
    throttles: Optional[Sequence[Type]] = None,
):
    """Build the request dependency.

    auth: "required" (default; 401 without a valid token), "optional" (anonymous
    allowed, but an invalid token is still rejected, as with DRF) or "none"
    (the Authorization header is ignored).
    throttles: throttle classes; ``None`` applies the defaults (user + anon).
    """
    from authentication.authentication import authenticate_request
    from apis.core.throttling import DEFAULT_THROTTLES, check_throttles

    throttle_classes = DEFAULT_THROTTLES if throttles is None else tuple(throttles)

    async def dependency(raw: Request) -> ApiRequest:
        data, files, file_lists = await _parse_body(raw)
        request = ApiRequest(raw, data, files, file_lists)
        raw.state.api_request = request
        if auth != "none":
            authenticate_request(request)
        view = _View(dict(raw.path_params), raw.scope.get("endpoint").__name__ if raw.scope.get("endpoint") else "")
        if auth == "required" and not request.user.is_authenticated:
            raise NotAuthenticated()
        for permission_class in permissions:
            permission = permission_class()
            if not permission.has_permission(request, view):
                if not request.user.is_authenticated:
                    raise NotAuthenticated()
                raise PermissionDenied(getattr(permission, "message", None))
        check_throttles(request, view, throttle_classes)
        return request

    return dependency


def require_fields(data: Any, *fields: str) -> None:
    """Raise a 400 ValidationError listing required fields missing from ``data``."""
    missing = {f: ["This field is required."] for f in fields if not isinstance(data, dict) or data.get(f) in (None, "")}
    if missing:
        raise ValidationError(missing)
