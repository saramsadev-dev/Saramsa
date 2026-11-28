"""Audit trail of user actions.

- ``AuditMiddleware``: ASGI middleware that writes one ``audit_events`` row per POST / PUT /
  PATCH / DELETE request (actor, workspace, project, route pattern, URL ids, status, outcome,
  request id, duration). Query the table to see who did what.
"""

from app.features.audit.middleware import AuditMiddleware

__all__ = ["AuditMiddleware"]
