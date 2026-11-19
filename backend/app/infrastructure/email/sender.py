from __future__ import annotations

import logging
import smtplib
import ssl
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from email.message import EmailMessage as MimeMessage

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailMessage:
    to: list[str]
    subject: str
    text: str
    html: str | None
    from_email: str

    def to_mime(self) -> MimeMessage:
        msg = MimeMessage()
        msg["Subject"] = self.subject
        msg["From"] = self.from_email
        msg["To"] = ", ".join(self.to)
        msg.set_content(self.text)
        if self.html:
            msg.add_alternative(self.html, subtype="html")
        return msg


#: Messages sent with the ``memory`` backend.
outbox: list[EmailMessage] = []


def send_email(
    to: str | Sequence[str], subject: str, text: str, html: str | None = None, *, from_email: str | None = None
) -> None:
    """Send one email through the configured backend. Raises if delivery fails."""
    settings = get_settings()
    recipients = [to] if isinstance(to, str) else [addr for addr in to if addr]
    if not recipients:
        raise ValueError("send_email needs at least one recipient")
    message = EmailMessage(
        to=recipients, subject=subject, text=text, html=html, from_email=from_email or settings.default_from_email
    )
    _BACKENDS[settings.email_backend](message, settings)


def _send_memory(message: EmailMessage, _: Settings) -> None:
    outbox.append(message)


def _send_console(message: EmailMessage, _: Settings) -> None:
    sys.stdout.write(message.to_mime().as_string() + "\n" + "-" * 79 + "\n")
    sys.stdout.flush()


def _send_smtp(message: EmailMessage, settings: Settings) -> None:
    context = ssl.create_default_context()
    if settings.email_use_ssl:
        conn: smtplib.SMTP = smtplib.SMTP_SSL(settings.email_host, settings.email_port, timeout=30, context=context)
    else:
        conn = smtplib.SMTP(settings.email_host, settings.email_port, timeout=30)
    try:
        if settings.email_use_tls and not settings.email_use_ssl:
            conn.starttls(context=context)
        if settings.email_host_user:
            conn.login(settings.email_host_user, settings.email_host_password)
        conn.send_message(message.to_mime(), from_addr=message.from_email, to_addrs=message.to)
    finally:
        try:
            conn.quit()
        except smtplib.SMTPException:
            pass


def _send_acs(message: EmailMessage, settings: Settings) -> None:
    if not settings.azure_email_connection_string:
        raise RuntimeError("EMAIL_BACKEND=acs needs AZURE_EMAIL_CONNECTION_STRING")
    from azure.communication.email import EmailClient

    content = {"subject": message.subject, "plainText": message.text}
    if message.html:
        content["html"] = message.html
    client = EmailClient.from_connection_string(settings.azure_email_connection_string)
    client.begin_send(
        {
            "senderAddress": message.from_email,
            "recipients": {"to": [{"address": addr} for addr in message.to]},
            "content": content,
        }
    ).result()


_BACKENDS = {"memory": _send_memory, "console": _send_console, "smtp": _send_smtp, "acs": _send_acs}
