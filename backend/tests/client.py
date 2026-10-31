"""Test client with the DRF ``APIClient`` conveniences the old tests relied on.

    client = ApiTestClient(app)
    client.force_authenticate(user)            # UserAccount, AppUser or dict
    resp = client.post("/api/x/", {"a": 1}, format="json")
    resp.status_code, resp.data                # .data is the parsed JSON body

``format="multipart"`` (or any file-like value in ``data``) sends a multipart
form, matching DRF's behaviour.
"""

from __future__ import annotations

import io
from typing import Any, Optional

from fastapi.testclient import TestClient


def _user_data(user: Any) -> dict:
    if isinstance(user, dict):
        return user
    if hasattr(user, "user_data"):
        return user.user_data
    return {
        "id": user.id,
        "email": getattr(user, "email", ""),
        "is_staff": getattr(user, "is_staff", False),
        "profile": getattr(user, "profile", None) or {},
    }


def token_for(user: Any) -> str:
    from apis.core.jwt_tokens import tokens_for_user

    return tokens_for_user(_user_data(user))["access"]


def _is_file(value: Any) -> bool:
    return hasattr(value, "read") or isinstance(value, (bytes, io.IOBase))


class ApiTestClient(TestClient):
    def __init__(self, app, **kwargs):
        kwargs.setdefault("base_url", "http://testserver")
        kwargs.setdefault("raise_server_exceptions", False)
        super().__init__(app, **kwargs)
        self._auth_header: Optional[str] = None

    def force_authenticate(self, user: Any = None, token: Optional[str] = None) -> None:
        if user is None and token is None:
            self._auth_header = None
        else:
            self._auth_header = f"Bearer {token or token_for(user)}"

    def credentials(self, HTTP_AUTHORIZATION: Optional[str] = None, **_) -> None:
        self._auth_header = HTTP_AUTHORIZATION

    def request(self, method, url, *args, data=None, format=None, **kwargs):  # type: ignore[override]
        headers = dict(kwargs.pop("headers", None) or {})
        if self._auth_header and "Authorization" not in headers:
            headers["Authorization"] = self._auth_header
        if data is not None and "json" not in kwargs and "files" not in kwargs and "content" not in kwargs:
            if method.upper() == "GET":
                kwargs["params"] = data
            elif format == "multipart" or (isinstance(data, dict) and any(_is_file(v) for v in data.values())):
                files, fields = {}, {}
                for key, value in data.items():
                    if _is_file(value):
                        name = getattr(value, "name", key)
                        content = value if isinstance(value, bytes) else value.read()
                        files[key] = (str(name).split("/")[-1], content)
                    else:
                        fields[key] = value
                kwargs["files"] = files
                kwargs["data"] = fields
            else:
                kwargs["json"] = data
        elif data is not None:
            kwargs["data"] = data
        response = super().request(method, url, *args, headers=headers, **kwargs)
        try:
            response.data = response.json()
        except ValueError:
            response.data = None
        return response

    def get(self, url, data=None, **kwargs):  # type: ignore[override]
        return self.request("GET", url, data=data, **kwargs)

    def post(self, url, data=None, format=None, **kwargs):  # type: ignore[override]
        return self.request("POST", url, data=data, format=format, **kwargs)

    def put(self, url, data=None, format=None, **kwargs):  # type: ignore[override]
        return self.request("PUT", url, data=data, format=format, **kwargs)

    def patch(self, url, data=None, format=None, **kwargs):  # type: ignore[override]
        return self.request("PATCH", url, data=data, format=format, **kwargs)

    def delete(self, url, data=None, format=None, **kwargs):  # type: ignore[override]
        return self.request("DELETE", url, data=data, format=format, **kwargs)
