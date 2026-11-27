"""Tests for the email backends (memory, console fallback, SMTP errors)."""

import pytest

from shared import mailer
from shared.config import get_settings
from shared.mailer import Attachment, EmailError, OutgoingEmail, send_email

EMAIL = OutgoingEmail(
    to="noura@example.edu",
    subject="Your certificate",
    body="Dear Noura, ...",
    attachments=[Attachment("certificate.pdf", b"%PDF-1.4 test")],
)


@pytest.fixture
def backend(monkeypatch):
    """Switch EMAIL_BACKEND (and SMTP settings) for one test."""

    def _use(name: str, **env: str) -> None:
        monkeypatch.setenv("EMAIL_BACKEND", name)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()

    yield _use
    get_settings.cache_clear()


def test_memory_backend_captures_message_with_attachment(backend):
    backend("memory")
    mailer.sent_messages.clear()
    assert send_email(EMAIL) == "memory"
    message = mailer.sent_messages[-1]
    assert message["To"] == "noura@example.edu"
    attachment = next(message.iter_attachments())
    assert attachment.get_filename() == "certificate.pdf"
    assert attachment.get_content() == b"%PDF-1.4 test"


def test_auto_falls_back_to_console_outbox_without_smtp(backend):
    backend("auto", SMTP_HOST="")
    outbox = get_settings().storage_path / "outbox"
    before = set(outbox.glob("*.eml")) if outbox.exists() else set()
    assert send_email(EMAIL) == "console"  # no exception, nothing sent
    new_files = set(outbox.glob("*.eml")) - before
    assert len(new_files) == 1
    assert b"Subject: Your certificate" in new_files.pop().read_bytes()


def test_auto_uses_smtp_when_host_is_set_and_reports_failures(backend):
    backend("auto", SMTP_HOST="127.0.0.1", SMTP_PORT="1", SMTP_TIMEOUT="2")
    assert mailer.backend_name() == "smtp"
    with pytest.raises(EmailError, match="Could not send email to noura@example.edu"):
        send_email(EMAIL)


def test_unknown_backend_is_an_error(backend):
    backend("pigeon")
    with pytest.raises(EmailError, match="Unknown EMAIL_BACKEND"):
        send_email(EMAIL)
