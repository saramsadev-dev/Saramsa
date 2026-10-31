"""ASGI entry point (kept so existing deployment commands that reference
``apis.asgi:application`` keep working)."""

from apis.main import app as application  # noqa: F401
