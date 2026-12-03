"""Tests for volunteer hours (volunteering events a student checked in to)."""

from services.attendance_service.database import db
from services.attendance_service.models import Attendance, CheckInMethod
from services.attendance_service.tests.conftest import (
    ADMIN,
    CLUB_ID,
    ENDED,
    LEADER_ID,
    STUDENT,
    STUDENT2,
    STUDENT_ID,
    VOLUNTEER,
    VOLUNTEER_CANCELLED,
    now,
    open_check_in,
    scan,
)
from shared.clients import EventGateway

URL = "/api/v1/volunteering"


def attend(user_id: int, *event_ids: int) -> None:
    """Write check-ins directly (the events are in the past)."""
    with db.session() as session:
        for event_id in event_ids:
            session.add(
                Attendance(
                    event_id=event_id,
                    club_id=CLUB_ID,
                    registration_id=user_id * 1000 + event_id,
                    user_id=user_id,
                    ticket_code=f"T{user_id}-{event_id}",
                    method=CheckInMethod.QR,
                    checked_in_at=now(),
                    checked_in_by_user_id=LEADER_ID,
                )
            )
        session.commit()


def test_hours_add_up_volunteering_events_only(client):
    # a regular event, a cancelled volunteering event and an unknown event don't count
    attend(STUDENT_ID, VOLUNTEER, VOLUNTEER_CANCELLED, ENDED, 999)
    response = client.get(f"{URL}/me", headers=STUDENT)
    assert response.status_code == 200
    body = response.json()
    assert body["total_hours"] == 3
    assert [e["event_id"] for e in body["events"]] == [VOLUNTEER]
    assert body["events"][0]["hours"] == 3


def test_no_check_ins_means_zero_hours(client):
    body = client.get(f"{URL}/me", headers=STUDENT).json()
    assert body == {"user_id": STUDENT_ID, "total_hours": 0, "events": []}


def test_regular_check_in_adds_no_hours(client):
    open_check_in(client)
    assert scan(client, "AAAA-AAAA-AAAA").status_code == 201
    assert client.get(f"{URL}/me", headers=STUDENT).json()["total_hours"] == 0


def test_only_admins_see_other_students_hours(client):
    attend(STUDENT_ID, VOLUNTEER)
    assert client.get(f"{URL}/users/{STUDENT_ID}", headers=STUDENT2).status_code == 403
    assert client.get(f"{URL}/users/{STUDENT_ID}", headers=STUDENT).status_code == 200
    as_admin = client.get(f"{URL}/users/{STUDENT_ID}", headers=ADMIN)
    assert as_admin.status_code == 200
    assert as_admin.json()["total_hours"] == 3


def test_lookup_without_ids_makes_no_call():
    class NoCalls:
        def post(self, *args, **kwargs):
            raise AssertionError("no request expected")

    assert EventGateway(client=NoCalls()).lookup_events([]) == {}
