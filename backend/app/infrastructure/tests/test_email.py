"""Outgoing email through the configured backend."""

from __future__ import annotations

import pytest

from app.core.config import Settings, get_settings
from app.infrastructure.email import outbox, send_email


@pytest.fixture(autouse=True)
def _empty_outbox():
    outbox.clear()
    yield
    outbox.clear()
    get_settings.cache_clear()


def test_memory_backend_records_the_message():
    send_email("ada@example.com", "Welcome", "Hello Ada", html="<p>Hello Ada</p>")

    assert len(outbox) == 1
    message = outbox[0]
    assert message.to == ["ada@example.com"]
    assert message.subject == "Welcome"
    assert message.text == "Hello Ada"
    assert message.html == "<p>Hello Ada</p>"
    assert message.from_email == get_settings().default_from_email


def test_multiple_recipients_are_kept():
    send_email(["a@example.com", "b@example.com"], "Hi", "body")
    assert outbox[0].to == ["a@example.com", "b@example.com"]


def test_console_backend_prints_the_message(monkeypatch, capsys):
    monkeypatch.setenv("EMAIL_BACKEND", "console")
    get_settings.cache_clear()

    send_email("ada@example.com", "Console subject", "console body", html="<b>x</b>")

    out = capsys.readouterr().out
    assert "Console subject" in out and "console body" in out
    assert outbox == []


def test_legacy_backend_names_still_resolve(monkeypatch):
    monkeypatch.setenv("EMAIL_BACKEND", "authentication.email_backend.AzureEmailBackend")
    assert Settings().email_backend == "acs"
    monkeypatch.setenv("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
    assert Settings().email_backend == "smtp"


def test_acs_backend_without_connection_string_fails_loudly(monkeypatch):
    monkeypatch.setenv("EMAIL_BACKEND", "acs")
    monkeypatch.setenv("AZURE_EMAIL_CONNECTION_STRING", "")
    get_settings.cache_clear()

    with pytest.raises(RuntimeError, match="AZURE_EMAIL_CONNECTION_STRING"):
        send_email("ada@example.com", "s", "t")
