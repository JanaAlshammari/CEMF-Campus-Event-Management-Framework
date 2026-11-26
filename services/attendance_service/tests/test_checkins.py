"""Tests for opening check-in, checking tickets in, rejection reasons and live counts."""

import pytest

from services.attendance_service.tests.conftest import (
    ADMIN,
    CANCELLED,
    DRAFT,
    ENDED,
    FUTURE,
    LATE,
    LEADER,
    RUNNING,
    STUDENT,
    STUDENT_ID,
    open_check_in,
    scan,
)

# ------------------------------------------------------------------ open / close


def test_leader_opens_and_closes_check_in(client):
    opened = open_check_in(client)
    assert opened.status_code == 200
    assert opened.json()["is_open"] is True
    closed = client.post(f"/api/v1/events/{RUNNING}/check-in/close", headers=LEADER)
    assert closed.json()["is_open"] is False
    again = client.post(f"/api/v1/events/{RUNNING}/check-in/close", headers=LEADER)
    assert again.status_code == 409


def test_admin_can_open_but_student_cannot(client):
    assert (
        client.post(f"/api/v1/events/{RUNNING}/check-in/open", headers=STUDENT).status_code == 403
    )
    assert client.post(f"/api/v1/events/{RUNNING}/check-in/open", headers=ADMIN).status_code == 200


@pytest.mark.parametrize(
    ("event_id", "code", "reason"),
    [(FUTURE, 400, "too_early"), (ENDED, 400, "event_ended"), (DRAFT, 409, "not_published")],
)
def test_check_in_can_only_open_at_the_right_time(client, event_id, code, reason):
    response = open_check_in(client, event_id)
    assert response.status_code == code
    assert response.json()["reason"] == reason


# ------------------------------------------------------------------ check-in


def test_qr_check_in_succeeds(client):
    open_check_in(client)
    response = scan(client, "AAAA-AAAA-AAAA")
    assert response.status_code == 201
    body = response.json()
    assert body["user_id"] == STUDENT_ID
    assert body["student_name"] == f"Student {STUDENT_ID}"
    assert body["method"] == "qr"
    assert body["late"] is False
    assert body["certificate_status"] == "pending"  # rendered in the background
    assert body["checked_in_count"] == 1


def test_manual_code_entry(client):
    open_check_in(client)
    response = scan(client, " aaaa-aaaa-aaaa ", method="manual")
    assert response.status_code == 201
    assert response.json()["method"] == "manual"


def test_second_scan_is_rejected_as_already_checked_in(client):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    again = scan(client, "AAAA-AAAA-AAAA")
    assert again.status_code == 409
    assert again.json()["reason"] == "already_checked_in"
    assert "already been used" in again.json()["detail"]


@pytest.mark.parametrize(
    ("code", "status", "reason"),
    [
        ("ZZZZ-ZZZZ-ZZZZ", 404, "not_found"),
        ("DDDD-DDDD-DDDD", 409, "wrong_event"),
        ("CCCC-CCCC-CCCC", 409, "cancelled"),
    ],
)
def test_rejections_have_clear_reasons(client, code, status, reason):
    open_check_in(client)
    response = scan(client, code)
    assert response.status_code == status
    assert response.json()["reason"] == reason
    assert response.json()["detail"]


def test_check_in_requires_open_check_in(client):
    response = scan(client, "AAAA-AAAA-AAAA")
    assert response.status_code == 409
    assert response.json()["reason"] == "check_in_closed"


def test_cancelled_event_rejects_check_in(client):
    response = scan(client, "AAAA-AAAA-AAAA", event_id=CANCELLED)
    assert response.json()["reason"] == "event_cancelled"


def test_only_organisers_check_in(client):
    open_check_in(client)
    response = client.post(
        f"/api/v1/events/{RUNNING}/check-ins",
        headers=STUDENT,
        json={"ticket_code": "AAAA-AAAA-AAAA"},
    )
    assert response.status_code == 403


def test_late_check_in_gets_no_certificate(client):
    open_check_in(client, LATE)
    body = scan(client, "EEEE-EEEE-EEEE", event_id=LATE).json()
    assert body["late"] is True
    assert body["certificate_status"] is None


def test_missing_attendance_record_is_repaired(client, registration_gw):
    """The ticket was marked used, but the attendance record was never saved."""
    open_check_in(client)
    registration_gw.check_in("AAAA-AAAA-AAAA", RUNNING)  # marks it used, no attendance row
    response = scan(client, "AAAA-AAAA-AAAA")
    assert response.status_code == 201


# ------------------------------------------------------------------ live counts


def test_summary_and_list(client):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    scan(client, "BBBB-BBBB-BBBB", method="manual")
    summary = client.get(f"/api/v1/events/{RUNNING}/check-ins/summary", headers=LEADER).json()
    assert summary["is_open"] is True
    assert summary["checked_in"] == 2
    assert summary["registered"] == 2  # the cancelled ticket doesn't count
    assert summary["qr_count"] == 1 and summary["manual_count"] == 1
    assert summary["last_check_in_at"] is not None

    attendees = client.get(f"/api/v1/events/{RUNNING}/check-ins", headers=LEADER).json()
    assert [a["student_name"] for a in attendees] == ["Student 31", "Student 30"]
    assert client.get(f"/api/v1/events/{RUNNING}/check-ins", headers=STUDENT).status_code == 403


def test_internal_attendance_check(client):
    from shared.testing import SERVICE_KEY_HEADERS

    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    url = f"/api/v1/internal/events/{RUNNING}/attendance/{STUDENT_ID}"
    assert client.get(url).status_code == 403
    attended = client.get(url, headers=SERVICE_KEY_HEADERS).json()
    assert attended["attended"] is True and attended["checked_in_at"] is not None
    absent = client.get(
        f"/api/v1/internal/events/{RUNNING}/attendance/999", headers=SERVICE_KEY_HEADERS
    )
    assert absent.json()["attended"] is False
