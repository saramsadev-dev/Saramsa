"""Password hashing compatible with the hashes Django wrote to ``users.password``.

New hashes use Django's default format (``pbkdf2_sha256$<iterations>$<salt>$<b64>``),
so the database stays readable by either implementation. Verification also
accepts PBKDF2-SHA1, Django's ``bcrypt_sha256$``/``bcrypt$`` formats, raw
legacy bcrypt hashes (``$2b$``/``$2a$``) and, in tests, unsalted MD5.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

import bcrypt

PBKDF2_ITERATIONS = 600_000  # Django 4.2 default
_SALT_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def _pbkdf2(password: str, salt: str, iterations: int, algorithm: str) -> str:
    digest = hashlib.pbkdf2_hmac(algorithm, password.encode(), salt.encode(), iterations)
    return base64.b64encode(digest).decode("ascii").strip()


def make_password(password: str, *, salt: str | None = None, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = salt or "".join(secrets.choice(_SALT_CHARS) for _ in range(22))
    return f"pbkdf2_sha256${iterations}${salt}${_pbkdf2(password, salt, iterations, 'sha256')}"


def check_password(password: str | None, encoded: str | None) -> bool:
    if password is None or not encoded:
        return False
    try:
        if encoded.startswith(("$2b$", "$2a$", "$2y$")):
            return bcrypt.checkpw(password.encode(), encoded.encode())
        algorithm, _, rest = encoded.partition("$")
        if algorithm in ("pbkdf2_sha256", "pbkdf2_sha1"):
            iterations, salt, expected = rest.split("$", 2)
            hash_name = "sha256" if algorithm == "pbkdf2_sha256" else "sha1"
            actual = _pbkdf2(password, salt, int(iterations), hash_name)
            return hmac.compare_digest(actual, expected)
        if algorithm == "bcrypt_sha256":
            prehashed = hashlib.sha256(password.encode()).hexdigest().encode()
            return bcrypt.checkpw(prehashed, rest.encode())
        if algorithm == "bcrypt":
            return bcrypt.checkpw(password.encode(), rest.encode())
        if algorithm == "md5":
            salt, expected = rest.split("$", 1)
            return hmac.compare_digest(hashlib.md5((salt + password).encode()).hexdigest(), expected)
    except (ValueError, TypeError):
        return False
    return False
