"""Outgoing email. ``EMAIL_BACKEND`` selects where messages go:

    console  print to stdout (local default)
    smtp     EMAIL_HOST / EMAIL_PORT / EMAIL_HOST_USER / EMAIL_HOST_PASSWORD / EMAIL_USE_TLS / EMAIL_USE_SSL
    acs      Azure Communication Services (AZURE_EMAIL_CONNECTION_STRING)
    memory   append to ``outbox`` (tests)
"""

from app.infrastructure.email.sender import EmailMessage, outbox, send_email

__all__ = ["EmailMessage", "outbox", "send_email"]
