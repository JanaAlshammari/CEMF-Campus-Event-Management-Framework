"""Tests for the internal ticket check-in endpoint used by the Attendance service."""

import threading
from concurrent.futures import ThreadPoolExecutor

from services.registration_service.database import db
from services.registration_service.services.registrations import check_in_ticket
from services.registration_service.tests.conftest import (
    FULL_SOON,
    PUBLISHED,
    STUDENT,
    STUDENT_ID,
    register,
)
from shared.testing import SERVICE_KEY_HEADERS

URL = "/api/v1/internal/tickets/check-in"


def _check(client, code, event_id=PUBLISHED):
    response = client.post(
        URL, headers=SERVICE_KEY_HEADERS, json={"ticket_code": code, "event_id": event_id}
    )
    assert response.status_code == 200
    return response.json()


def test_accepts_once_then_already_checked_in(client):
    code = register(client, STUDENT).json()["ticket"]["ticket_code"]
    first = _check(client, code)
    assert first["result"] == "accepted"
    assert first["user_id"] == STUDENT_ID
    assert first["checked_in_at"] is not None
    second = _check(client, code)
    assert second["result"] == "already_checked_in"
    assert second["checked_in_at"] == first["checked_in_at"]
    # the student's ticket now shows the check-in
    mine = client.get("/api/v1/registrations/me", headers=STUDENT).json()
    assert mine[0]["ticket"]["checked_in_at"] is not None


def test_manual_entry_is_normalised(client):
    code = register(client, STUDENT).json()["ticket"]["ticket_code"]
    sloppy = code.lower().replace("-", " ")
    assert _check(client, sloppy)["result"] == "accepted"


def test_unknown_ticket(client):
    result = _check(client, "AAAA-BBBB-CCCC")
    assert result["result"] == "not_found"
    assert result["user_id"] is None


def test_wrong_event_reveals_nothing_about_the_student(client):
    code = register(client, STUDENT, FULL_SOON).json()["ticket"]["ticket_code"]
    result = _check(client, code, PUBLISHED)
    assert result["result"] == "wrong_event"
    assert result["user_id"] is None and result["registration_id"] is None


def test_cancelled_registration(client):
    reg = register(client, STUDENT).json()
    client.post(f"/api/v1/registrations/{reg['id']}/cancel", headers=STUDENT)
    result = _check(client, reg["ticket"]["ticket_code"])
    assert result["result"] == "cancelled"
    assert "registration was cancelled" in result["message"]


def test_ticket_of_cancelled_event(client):
    code = register(client, STUDENT).json()["ticket"]["ticket_code"]
    client.post(
        f"/api/v1/internal/events/{PUBLISHED}/registrations/cancel", headers=SERVICE_KEY_HEADERS
    )
    result = _check(client, code)
    assert result["result"] == "cancelled"
    assert "event was cancelled" in result["message"]


def test_requires_service_key(client):
    assert client.post(URL, json={"ticket_code": "X", "event_id": 1}).status_code == 403


def test_two_scanners_at_once_accept_exactly_one(client):
    code = register(client, STUDENT).json()["ticket"]["ticket_code"]
    scanners = 6
    barrier = threading.Barrier(scanners)

    def scan(_: int) -> str:
        with db.session() as session:
            barrier.wait()
            return check_in_ticket(session, code, PUBLISHED).result.value

    with ThreadPoolExecutor(max_workers=scanners) as pool:
        results = list(pool.map(scan, range(scanners)))
    assert results.count("accepted") == 1
    assert results.count("already_checked_in") == scanners - 1
