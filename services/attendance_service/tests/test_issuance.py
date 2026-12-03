"""Tests for post-event certificate issuance and email delivery."""

from datetime import timedelta

import pytest

from services.attendance_service.database import db
from services.attendance_service.main import app
from services.attendance_service.models import Attendance, Certificate, CheckInMethod
from services.attendance_service.services import certificates as certificate_service
from services.attendance_service.services import issuance
from services.attendance_service.services.gateways import get_event_gateway
from services.attendance_service.tests.conftest import (
    ENDED,
    LEADER,
    LEADER_ID,
    RUNNING,
    STUDENT,
    STUDENT2_ID,
    STUDENT_ID,
    FakeEventGateway,
    open_check_in,
    scan,
)
from shared import mailer
from shared.mailer import EmailError

ISSUE = f"/api/v1/certificates/events/{ENDED}/issue"
STATUS = f"/api/v1/certificates/events/{ENDED}"


@pytest.fixture(autouse=True)
def outbox():
    """Captured emails (memory backend)."""
    mailer.sent_messages.clear()
    yield mailer.sent_messages
    mailer.sent_messages.clear()


@pytest.fixture
def ended_attendance():
    """STUDENT checked in on time and STUDENT2 an hour late at the ENDED event."""
    start = FakeEventGateway().events[ENDED].start_time
    with db.session() as session:
        for registration_id, user_id, minutes in ((201, STUDENT_ID, 5), (202, STUDENT2_ID, 60)):
            session.add(
                Attendance(
                    event_id=ENDED,
                    club_id=10,
                    registration_id=registration_id,
                    user_id=user_id,
                    ticket_code=f"TEST-0000-{registration_id}",
                    method=CheckInMethod.QR,
                    checked_in_at=start + timedelta(minutes=minutes),
                    checked_in_by_user_id=LEADER_ID,
                )
            )
        session.commit()


def test_issue_emails_every_verified_attendee(client, ended_attendance, outbox):
    response = client.post(ISSUE, headers=LEADER)
    assert response.status_code == 202
    body = response.json()
    assert body["attendees"] == 2
    assert body["queued"] == 1  # the late arrival is not a verified attendee
    assert body["skipped_late"] == 1
    assert body["finalized_at"] is not None

    # the background task has run: one email, sent to the registered address, PDF attached
    assert len(outbox) == 1
    message = outbox[0]
    assert message["To"] == f"u{STUDENT_ID}@example.edu"
    assert "certificate of attendance" in message["Subject"].lower()
    assert f"Student {STUDENT_ID}" in message.get_body().get_content()
    pdf = next(message.iter_attachments())
    assert pdf.get_content_type() == "application/pdf"
    assert pdf.get_content().startswith(b"%PDF")

    status = client.get(STATUS, headers=LEADER).json()
    assert status["emailed"] == 1 and status["failed"] == 0 and status["finalized_at"]
    rows = {r["user_id"]: r for r in status["rows"]}
    assert rows[STUDENT_ID]["email_status"] == "sent"
    assert rows[STUDENT_ID]["certificate_status"] == "issued"
    assert rows[STUDENT2_ID]["eligible"] is False and rows[STUDENT2_ID]["email_status"] is None

    # the student can download the same certificate
    certs = client.get("/api/v1/certificates/me", headers=STUDENT).json()
    assert certs[0]["certificate_uid"] == rows[STUDENT_ID]["certificate_uid"]


def test_running_again_does_not_resend(client, ended_attendance, outbox):
    client.post(ISSUE, headers=LEADER)
    again = client.post(ISSUE, headers=LEADER).json()
    assert again["queued"] == 0 and again["already_emailed"] == 1
    assert len(outbox) == 1


def test_failed_email_is_recorded_and_retried(client, ended_attendance, outbox, monkeypatch):
    def broken(_email):
        raise EmailError("SMTP server refused the connection")

    monkeypatch.setattr(issuance, "send_email", broken)
    client.post(ISSUE, headers=LEADER)
    row = next(
        r for r in client.get(STATUS, headers=LEADER).json()["rows"] if r["user_id"] == STUDENT_ID
    )
    assert row["email_status"] == "failed"
    assert "refused" in row["email_error"]

    monkeypatch.setattr(issuance, "send_email", mailer.send_email)
    retry = client.post(ISSUE, headers=LEADER).json()
    assert retry["queued"] == 1
    assert len(outbox) == 1


def test_certificate_from_check_in_is_reused(client, outbox):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")  # RUNNING event: certificate created at check-in
    with db.session() as session:  # not visible to the student until published
        uid = session.query(Certificate).one().certificate_uid
    assert client.get("/api/v1/certificates/me", headers=STUDENT).json() == []

    # the event is over now
    gateway = FakeEventGateway()
    running = gateway.events[RUNNING]
    gateway.events[RUNNING] = running.model_copy(
        update={"end_time": running.start_time + timedelta(minutes=5)}
    )
    app.dependency_overrides[get_event_gateway] = lambda: gateway

    result = client.post(f"/api/v1/certificates/events/{RUNNING}/issue", headers=LEADER).json()
    assert result["queued"] == 1 and result["published"] == 1
    assert len(outbox) == 1
    assert uid in next(outbox[0].iter_attachments()).get_filename()  # same certificate
    # publishing released it to the student
    mine = client.get("/api/v1/certificates/me", headers=STUDENT).json()
    assert [c["certificate_uid"] for c in mine] == [uid]


def test_issue_rules(client, ended_attendance):
    early = client.post(f"/api/v1/certificates/events/{RUNNING}/issue", headers=LEADER)
    assert early.status_code == 400 and early.json()["reason"] == "event_not_ended"
    assert client.post(ISSUE, headers=STUDENT).status_code == 403
    assert client.get(STATUS, headers=STUDENT).status_code == 403


def test_long_names_shrink_to_fit_the_standard_template():
    from datetime import datetime, timezone

    long_name = "Abdulrahman Mohammed Abdullah Al-Qahtani Al-Shammari Al-Dossary " * 2
    fields = certificate_service.CertificateFields(
        student_name=long_name,
        event_title="A very long event title " * 6,
        event_date=datetime(2026, 12, 10, tzinfo=timezone.utc),
        club_name="Computer Science Club",
        certificate_uid="CEMF-2026-ABCD-EFGH",
        issued_at=datetime(2026, 12, 11, tzinfo=timezone.utc),
    )
    size = certificate_service._fitted_size(
        long_name,
        "Helvetica-Bold",
        certificate_service.NAME_SIZE,
        certificate_service.TEXT_MAX_WIDTH,
    )
    assert size < certificate_service.NAME_SIZE
    assert certificate_service.render_certificate(fields).startswith(b"%PDF")
