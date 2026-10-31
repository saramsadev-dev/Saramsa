"""Outgoing email (replacement for ``django.core.mail``).

``EmailMultiAlternatives`` keeps Django's interface, so callers are unchanged
apart from the import. The backend is chosen by ``EMAIL_BACKEND``:

    console  print to stdout (DEBUG default)
    smtp     EMAIL_HOST / EMAIL_PORT / EMAIL_HOST_USER / ... (production default)
    acs      Azure Communication Services (AZURE_EMAIL_CONNECTION_STRING)
    locmem   append to ``outbox`` (tests)

The old Django dotted paths (``django.core.mail.backends.smtp.EmailBackend``,
``authentication.email_backend.AzureEmailBackend`` ...) are still accepted so
existing App Service settings keep working.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
import sys
from email.message import EmailMessage as _MimeMessage
from typing import Iterable, List, Optional, Sequence, Tuple

from apis.config import settings

logger = logging.getLogger(__name__)

#: Messages sent with the ``locmem`` backend (tests read and clear this).
outbox: List["EmailMultiAlternatives"] = []

_ALIASES = {
    "django.core.mail.backends.console.EmailBackend": "console",
    "django.core.mail.backends.smtp.EmailBackend": "smtp",
    "django.core.mail.backends.locmem.EmailBackend": "locmem",
    "authentication.email_backend.AzureEmailBackend": "acs",
}


class EmailMultiAlternatives:
    content_subtype = "plain"

    def __init__(
        self,
        subject: str = "",
        body: str = "",
        from_email: Optional[str] = None,
        to: Optional[Sequence[str]] = None,
        bcc: Optional[Sequence[str]] = None,
        cc: Optional[Sequence[str]] = None,
        reply_to: Optional[Sequence[str]] = None,
        alternatives: Optional[List[Tuple[str, str]]] = None,
        **_ignored,
    ):
        self.subject = subject
        self.body = body
        self.from_email = from_email or settings.DEFAULT_FROM_EMAIL
        self.to = list(to or [])
        self.cc = list(cc or [])
        self.bcc = list(bcc or [])
        self.reply_to = list(reply_to or [])
        self.alternatives: List[Tuple[str, str]] = list(alternatives or [])

    def attach_alternative(self, content: str, mimetype: str) -> None:
        self.alternatives.append((content, mimetype))

    def recipients(self) -> List[str]:
        return [a for a in self.to + self.cc + self.bcc if a]

    def send(self, fail_silently: bool = False) -> int:
        if not self.recipients():
            return 0
        return get_backend(fail_silently=fail_silently).send_messages([self])

    def html(self) -> Optional[str]:
        if self.content_subtype == "html" and self.body:
            return self.body
        for content, mimetype in self.alternatives:
            if mimetype == "text/html":
                return content
        return None

    def to_mime(self) -> _MimeMessage:
        msg = _MimeMessage()
        msg["Subject"] = self.subject
        msg["From"] = self.from_email
        if self.to:
            msg["To"] = ", ".join(self.to)
        if self.cc:
            msg["Cc"] = ", ".join(self.cc)
        if self.reply_to:
            msg["Reply-To"] = ", ".join(self.reply_to)
        msg.set_content(self.body or "")
        html = self.html()
        if html and self.content_subtype != "html":
            msg.add_alternative(html, subtype="html")
        return msg


class EmailMessage(EmailMultiAlternatives):
    pass


def send_mail(subject, message, from_email, recipient_list, fail_silently=False, html_message=None, **_):
    mail = EmailMultiAlternatives(subject, message, from_email, recipient_list)
    if html_message:
        mail.attach_alternative(html_message, "text/html")
    return mail.send(fail_silently=fail_silently)


class _Backend:
    def __init__(self, fail_silently: bool = False):
        self.fail_silently = fail_silently

    def send_messages(self, messages: Iterable[EmailMultiAlternatives]) -> int:
        raise NotImplementedError


class ConsoleBackend(_Backend):
    def send_messages(self, messages):
        count = 0
        for message in messages:
            sys.stdout.write(message.to_mime().as_string() + "\n" + "-" * 79 + "\n")
            count += 1
        sys.stdout.flush()
        return count


class LocmemBackend(_Backend):
    def send_messages(self, messages):
        messages = list(messages)
        outbox.extend(messages)
        return len(messages)


class SmtpBackend(_Backend):
    def send_messages(self, messages):
        messages = list(messages)
        if not messages:
            return 0
        try:
            if settings.EMAIL_USE_SSL:
                conn = smtplib.SMTP_SSL(settings.EMAIL_HOST, settings.EMAIL_PORT, timeout=30,
                                        context=ssl.create_default_context())
            else:
                conn = smtplib.SMTP(settings.EMAIL_HOST, settings.EMAIL_PORT, timeout=30)
                if settings.EMAIL_USE_TLS:
                    conn.starttls(context=ssl.create_default_context())
            if settings.EMAIL_HOST_USER:
                conn.login(settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD)
        except Exception:
            if self.fail_silently:
                logger.exception("SMTP connection failed")
                return 0
            raise
        sent = 0
        try:
            for message in messages:
                try:
                    conn.send_message(message.to_mime(), from_addr=message.from_email, to_addrs=message.recipients())
                    sent += 1
                except Exception:
                    if not self.fail_silently:
                        raise
                    logger.exception("SMTP send failed")
        finally:
            try:
                conn.quit()
            except Exception:
                pass
        return sent


def get_backend(fail_silently: bool = False) -> _Backend:
    name = _ALIASES.get(settings.EMAIL_BACKEND, settings.EMAIL_BACKEND)
    if name == "console":
        return ConsoleBackend(fail_silently)
    if name == "locmem":
        return LocmemBackend(fail_silently)
    if name == "acs":
        from authentication.email_backend import AzureEmailBackend

        return AzureEmailBackend(fail_silently=fail_silently)
    return SmtpBackend(fail_silently)
