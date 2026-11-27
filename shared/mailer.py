"""Outgoing email with three interchangeable backends.

* ``smtp``    - real sending through the SMTP server configured in .env
* ``console`` - development fallback: logs the email and saves it as an ``.eml``
                file in ``storage/outbox/`` (open it with any mail program)
* ``memory``  - tests: messages are kept in ``sent_messages``; nothing leaves the process

``EMAIL_BACKEND=auto`` (the default) uses ``smtp`` when ``SMTP_HOST`` is set and
``console`` otherwise, so a missing SMTP configuration never breaks local runs.
"""

import logging
import smtplib
import ssl
import uuid
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import parseaddr

from shared.config import get_settings

logger = logging.getLogger("cemf.mail")

# Filled by the memory backend (tests inspect and clear it).
sent_messages: list[EmailMessage] = []


@dataclass
class Attachment:
    """A file attached to an email."""

    filename: str
    content: bytes
    mime_type: str = "application/pdf"


@dataclass
class OutgoingEmail:
    """An email to send."""

    to: str
    subject: str
    body: str
    attachments: list[Attachment] = field(default_factory=list)


class EmailError(Exception):
    """Sending failed (the message explains why)."""


def backend_name() -> str:
    """The backend that will actually be used."""
    settings = get_settings()
    backend = settings.email_backend.lower()
    if backend == "auto":
        return "smtp" if settings.smtp_host else "console"
    return backend


def build_message(email: OutgoingEmail) -> EmailMessage:
    """Turn an OutgoingEmail into a standard MIME message."""
    settings = get_settings()
    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = email.to
    message["Subject"] = email.subject
    domain = parseaddr(settings.smtp_from)[1].split("@")[-1] or "cemf"
    message["Message-ID"] = f"<{uuid.uuid4().hex}@{domain}>"
    message.set_content(email.body)
    for attachment in email.attachments:
        maintype, subtype = attachment.mime_type.split("/", 1)
        message.add_attachment(
            attachment.content, maintype=maintype, subtype=subtype, filename=attachment.filename
        )
    return message


def send_email(email: OutgoingEmail) -> str:
    """Send one email with the configured backend. Returns the backend used.

    Raises EmailError when the SMTP server refuses or can't be reached.
    """
    message = build_message(email)
    backend = backend_name()
    if backend == "memory":
        sent_messages.append(message)
    elif backend == "console":
        _save_to_outbox(message)
    elif backend == "smtp":
        _send_smtp(message)
    else:
        raise EmailError(f"Unknown EMAIL_BACKEND '{backend}' (use auto, smtp, console or memory)")
    return backend


def _save_to_outbox(message: EmailMessage) -> None:
    """Development fallback: log the email and keep a copy in storage/outbox/."""
    outbox = get_settings().storage_path / "outbox"
    outbox.mkdir(parents=True, exist_ok=True)
    path = outbox / f"{uuid.uuid4().hex}.eml"
    path.write_bytes(bytes(message))
    logger.info("SMTP not configured - email to %s saved to %s", message["To"], path)


def _send_smtp(message: EmailMessage) -> None:
    """Send through the configured SMTP server (STARTTLS or SSL)."""
    settings = get_settings()
    context = ssl.create_default_context()
    try:
        if settings.smtp_use_ssl:
            server: smtplib.SMTP = smtplib.SMTP_SSL(
                settings.smtp_host,
                settings.smtp_port,
                timeout=settings.smtp_timeout,
                context=context,
            )
        else:
            server = smtplib.SMTP(
                settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout
            )
        with server:
            if settings.smtp_use_tls and not settings.smtp_use_ssl:
                server.starttls(context=context)
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailError(f"Could not send email to {message['To']}: {exc}") from exc
