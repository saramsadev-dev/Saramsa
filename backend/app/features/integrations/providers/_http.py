"""The HTTP plumbing every provider client shares.

Requests go through ``httpx`` with ``transport`` (None = the real network; tests
install an ``httpx.MockTransport``). A 429 is retried after ``Retry-After``
(capped); other responses are returned for the client to judge with ``raise_for``.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from app.core.errors import AppError, UpstreamError

logger = logging.getLogger(__name__)

#: HTTP transport for provider calls; None uses the network. Tests put a scripted one here.
transport: httpx.BaseTransport | None = None

TIMEOUT_SECONDS = 30.0
MAX_RETRIES_ON_429 = 2
MAX_RETRY_WAIT_SECONDS = 10.0


class ProviderRejected(AppError):
    """The provider refused the request: bad credentials, missing permission, invalid input."""

    status_code, code, default_message = 422, "provider_rejected", "The provider rejected the request"


def _retry_after(response: httpx.Response) -> float:
    try:
        return max(0.0, float(response.headers.get("Retry-After", "1")))
    except ValueError:
        return 1.0


def send(label: str, method: str, url: str, **kwargs: Any) -> httpx.Response:
    """One request to a provider. Network failures and timeouts become ``UpstreamError``."""
    with httpx.Client(transport=transport, timeout=TIMEOUT_SECONDS) as client:
        for attempt in range(MAX_RETRIES_ON_429 + 1):
            try:
                response = client.request(method, url, **kwargs)
            except httpx.TimeoutException as exc:
                raise UpstreamError(f"{label} did not respond in time") from exc
            except httpx.HTTPError as exc:
                raise UpstreamError(f"Could not reach {label}: {exc}") from exc
            if response.status_code != 429 or attempt == MAX_RETRIES_ON_429:
                return response
            wait = min(_retry_after(response), MAX_RETRY_WAIT_SECONDS)
            logger.warning("%s rate limited; retrying in %.1fs", label, wait)
            time.sleep(wait)
    raise AssertionError("unreachable")


def error_detail(response: httpx.Response) -> str:
    """The provider's own error message, from the usual JSON shapes, else the body text."""
    try:
        data = response.json()
    except ValueError:
        return response.text[:300]
    messages: list[str] = []
    if isinstance(data, dict):
        if isinstance(data.get("message"), str):
            messages.append(data["message"])
        if isinstance(data.get("error"), str):
            messages.append(data["error"])
        messages += [m for m in data.get("errorMessages") or [] if isinstance(m, str)]
        errors = data.get("errors")
        if isinstance(errors, dict):
            messages += [f"{k}: {v}" for k, v in errors.items()]
        elif isinstance(errors, list):
            messages += [e["message"] for e in errors if isinstance(e, dict) and isinstance(e.get("message"), str)]
    return "; ".join(messages) or response.text[:300]


def raise_for(label: str, response: httpx.Response) -> None:
    """401/403 → ``ProviderRejected`` about credentials, other 4xx → ``ProviderRejected`` with
    the provider's message, 429/5xx → ``UpstreamError`` (502)."""
    status = response.status_code
    if status < 400:
        return
    detail = error_detail(response)
    if status == 401:
        raise ProviderRejected(f"{label} rejected the credentials: check the token and try again")
    if status == 403:
        raise ProviderRejected(f"{label} denied access: the token lacks the needed permissions ({detail})")
    if status == 429:
        raise UpstreamError(f"{label} rate limit reached; try again shortly")
    if status < 500:
        raise ProviderRejected(f"{label} rejected the request: {detail}")
    raise UpstreamError(f"{label} failed (HTTP {status}): {detail}")
