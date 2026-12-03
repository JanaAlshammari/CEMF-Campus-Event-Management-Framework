"""Tests for publishing certificates (attendance and end of term) and the Excel export."""

import io
from datetime import timedelta

import pytest

from shared import mailer
from services.attendance_service.database import db
from services.attendance_service.main import app
from services.attendance_service.models import Attendance, CheckInMethod, TermCertificate
from services.attendance_service.services.gateways import get_event_gateway
from services.attendance_service.tests.conftest import (
    ADMIN,
    CLUB_ID,
    LEADER,
    LEADER_ID,
    OTHER_CLUB_ID,
    PRESIDENT,
    RUNNING,
    STUDENT,
    STUDENT2_ID,
    STUDENT_ID,
    VOLUNTEER,
    VOLUNTEER_OTHER_CLUB,
    FakeEventGateway,
    now,
    open_check_in,
    scan,
)

TERM = "/api/v1/volunteering/term-certificates"
REVIEW = "/api/v1/certificates/term/review"
PUBLISH = "/api/v1/certificates/term/publish"


@pytest.fixture(autouse=True)
def outbox():
    mailer.sent_messages.clear()
    yield mailer.sent_messages
    mailer.sent_messages.clear()


def attend(user_id: int, event_id: int, club_id: int = CLUB_ID) -> None:
    with db.session() as session:
        session.add(
            Attendance(
                event_id=event_id,
                club_id=club_id,
                registration_id=user_id * 1000 + event_id,
                user_id=user_id,
                ticket_code=f"T{user_id}-{event_id}",
                method=CheckInMethod.QR,
                checked_in_at=now(),
                checked_in_by_user_id=LEADER_ID,
            )
        )
        session.commit()


def issue_term(client) -> list[dict]:
    body = {
        "term_label": "Fall 2026",
        "start_time": (now() - timedelta(days=30)).isoformat(),
        "end_time": (now() - timedelta(minutes=1)).isoformat(),
    }
    return client.post(TERM, headers=ADMIN, json=body).json()["certificates"]


# ---------------------------------------------------------------- attendance


def test_attendance_certificates_are_released_by_the_publish_action(client, notices, outbox):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    assert client.get("/api/v1/certificates/me", headers=STUDENT).json() == []

    status = client.get(f"/api/v1/certificates/events/{RUNNING}", headers=LEADER).json()
    assert status["published"] == 0 and status["rows"][0]["published"] is False

    gateway = FakeEventGateway()  # the event has ended
    running = gateway.events[RUNNING]
    gateway.events[RUNNING] = running.model_copy(
        update={"end_time": running.start_time + timedelta(minutes=5)}
    )
    app.dependency_overrides[get_event_gateway] = lambda: gateway
    result = client.post(f"/api/v1/certificates/events/{RUNNING}/issue", headers=LEADER).json()
    assert result["published"] == 1

    assert len(client.get("/api/v1/certificates/me", headers=STUDENT).json()) == 1
    assert [n["user_id"] for n in notices.items] == [STUDENT_ID]
    assert notices.items[0]["link"] == "/pages/profile.html#certificates"
    assert len(outbox) == 1
    status = client.get(f"/api/v1/certificates/events/{RUNNING}", headers=LEADER).json()
    assert status["published"] == 1

    # publishing again doesn't notify twice
    client.post(f"/api/v1/certificates/events/{RUNNING}/issue", headers=LEADER)
    assert len(notices.items) == 1


# ---------------------------------------------------------------- end of term


def test_president_reviews_and_publishes_their_club_certificates(client, notices, outbox):
    attend(STUDENT_ID, VOLUNTEER)
    attend(STUDENT2_ID, VOLUNTEER_OTHER_CLUB, OTHER_CLUB_ID)  # another club, another college
    issued = issue_term(client)
    assert {c["is_published"] for c in issued} == {False}

    review = client.get(REVIEW, headers=PRESIDENT, params={"club_id": CLUB_ID}).json()
    assert [c["user_id"] for c in review] == [STUDENT_ID]  # only certificates with their club
    mine = review[0]
    preview = client.get(f"/api/v1{mine['preview_url'][len('/api/v1'):]}", headers=PRESIDENT)
    assert preview.status_code == 200 and preview.content.startswith(b"%PDF")

    published = client.post(
        PUBLISH,
        headers=PRESIDENT,
        json={"club_id": CLUB_ID, "certificate_uids": [mine["certificate_uid"]]},
    ).json()
    assert published == {"published": 1, "already_published": 0}
    visible = client.get("/api/v1/certificates/term/me", headers=STUDENT).json()
    assert [c["certificate_uid"] for c in visible] == [mine["certificate_uid"]]
    assert [n["user_id"] for n in notices.items] == [STUDENT_ID]
    assert len(outbox) == 1 and "Fall 2026" in outbox[0]["Subject"]
    with db.session() as session:
        row = session.query(TermCertificate).filter_by(user_id=STUDENT_ID).one()
        assert row.email_status == "sent" and row.published_by_user_id == 20

    again = client.post(
        PUBLISH,
        headers=PRESIDENT,
        json={"club_id": CLUB_ID, "certificate_uids": [mine["certificate_uid"]]},
    ).json()
    assert again == {"published": 0, "already_published": 1}


def test_officers_publish_only_their_own_clubs(client):
    attend(STUDENT2_ID, VOLUNTEER_OTHER_CLUB, OTHER_CLUB_ID)
    [other] = issue_term(client)
    uid = other["certificate_uid"]
    # the president of CLUB_ID can't publish (or preview) another club's certificate
    wrong_club = client.post(
        PUBLISH, headers=PRESIDENT, json={"club_id": CLUB_ID, "certificate_uids": [uid]}
    )
    assert wrong_club.status_code == 403
    assert (
        client.get(f"/api/v1/certificates/term/{uid}/preview", headers=PRESIDENT).status_code == 404
    )
    not_officer = client.post(
        PUBLISH, headers=PRESIDENT, json={"club_id": OTHER_CLUB_ID, "certificate_uids": [uid]}
    )
    assert not_officer.status_code == 403
    # committee leaders and students can't publish
    for headers in (LEADER, STUDENT):
        response = client.post(
            PUBLISH, headers=headers, json={"club_id": CLUB_ID, "certificate_uids": [uid]}
        )
        assert response.status_code == 403
    assert (
        client.post(PUBLISH, headers=PRESIDENT, json={"certificate_uids": [uid]}).status_code == 400
    )
    # admins can publish any certificate
    ok = client.post(PUBLISH, headers=ADMIN, json={"certificate_uids": [uid]})
    assert ok.json()["published"] == 1
    unknown = client.post(
        PUBLISH, headers=ADMIN, json={"certificate_uids": ["CEMF-0000-XXXX-YYYY"]}
    )
    assert unknown.status_code == 404


# ---------------------------------------------------------------- Excel export


def test_admin_downloads_an_excel_workbook(client):
    from openpyxl import load_workbook

    attend(STUDENT_ID, VOLUNTEER)
    attend(STUDENT2_ID, VOLUNTEER)
    response = client.get(
        f"/api/v1/volunteering/export?club_id={CLUB_ID}&format=xlsx", headers=ADMIN
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert 'filename="Volunteer hours - Computer Science Club.xlsx"' in (
        response.headers["content-disposition"]
    )
    workbook = load_workbook(io.BytesIO(response.content))
    assert workbook.sheetnames == ["Volunteer hours", "Check-ins"]
    totals = list(workbook["Volunteer hours"].iter_rows(values_only=True))
    assert totals[0][:5] == (
        "Student name",
        "Email",
        "National ID",
        "University ID",
        "Total volunteer hours",
    )
    national_ids = {row[2] for row in totals[1:]}
    assert national_ids == {f"10000000{STUDENT_ID}", f"10000000{STUDENT2_ID}"}  # kept as text
    assert {row[4] for row in totals[1:]} == {3}
    assert len(list(workbook["Check-ins"].iter_rows())) == 3

    assert (
        client.get(
            f"/api/v1/volunteering/export?club_id={CLUB_ID}&format=xlsx", headers=LEADER
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/volunteering/export?club_id={CLUB_ID}&format=pdf", headers=ADMIN
        ).status_code
        == 400
    )
