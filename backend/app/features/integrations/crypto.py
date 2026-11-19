"""Encryption at rest for integration credentials.

Fernet (AES-128-CBC + HMAC-SHA256) with a key derived from ``SECRET_KEY`` by
PBKDF2-SHA256 (100k rounds, fixed salt), the same derivation as legacy. Rotating
``SECRET_KEY`` makes stored credentials unreadable: accounts must be reconnected.
"""

from __future__ import annotations

import base64
import hashlib
import json
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import AppError

_SALT = b"saramsa_integrations_salt"


class CredentialsUnreadable(AppError):
    status_code, code, default_message = 409, "credentials_unreadable", (
        "The stored credentials can no longer be read; reconnect this integration"
    )


@lru_cache(maxsize=4)
def _fernet(secret_key: str) -> Fernet:
    key = hashlib.pbkdf2_hmac("sha256", secret_key.encode("utf-8"), _SALT, 100_000)
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_credentials(credentials: dict[str, str]) -> str:
    return _fernet(get_settings().secret_key).encrypt(json.dumps(credentials).encode("utf-8")).decode("ascii")


def decrypt_credentials(ciphertext: str) -> dict[str, str]:
    try:
        return json.loads(_fernet(get_settings().secret_key).decrypt(ciphertext.encode("ascii")))
    except (InvalidToken, ValueError) as exc:
        raise CredentialsUnreadable() from exc
