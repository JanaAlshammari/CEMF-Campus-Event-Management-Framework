"""Tests for registering, capacity, duplicates, tickets, cancellation and organiser views."""

import base64
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from services.registration_service.database import db
from services.registration_service.services.registrations import register as register_service
from services.registration_service.services.tickets import normalize_ticket_code
from services.registration_service.tests.conftest import (
    ADMIN,
    CANCELLED,
    DRAFT,
    FULL_SOON,
    LEADER,
    OTHER_LEADER,
    PUBLISHED,
    STARTED,
    STUDENT,
    STUDENT2,
    FakeEventGateway,
    _event,
    register,
)
from shared.auth import CurrentUser, GlobalRole
from shared.errors import BadRequestError, ConflictError
from shared.security import create_access_token

TICKET_RE = re.compile(r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")


def test_student_registers_and_gets_ticket(client):
    response = register(client, STUDENT)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "confirmed"
    assert body["club_id"] == 10
    assert TICKET_RE.match(body["ticket"]["ticket_code"])
    assert body["ticket"]["is_valid"] is True


def test_one_registration_per_student_per_event(client):
    assert register(client, STUDENT).status_code == 201
    duplicate = register(client, STUDENT)
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "You are already registered for this event"


def test_full_event_rejects_with_400(client):
    assert register(client, STUDENT, FULL_SOON).status_code == 201
    full = register(client, STUDENT2, FULL_SOON)
    assert full.status_code == 400
    assert full.json()["detail"] == "This event is full"


@pytest.mark.parametrize(
    ("event_id", "code"),
    [(DRAFT, 404), (CANCELLED, 400), (STARTED, 400), (999, 404)],
)
def test_cannot_register_for_unavailable_events(client, event_id, code):
    assert register(client, STUDENT, event_id).status_code == code


def test_only_students_register(client):
    assert register(client, ADMIN).status_code == 403


def test_cancel_releases_seat_and_invalidates_ticket(client):
    first = register(client, STUDENT, FULL_SOON).json()
    cancel = client.post(f"/api/v1/registrations/{first['id']}/cancel", headers=STUDENT)
    assert cancel.status_code == 200
    body = cancel.json()
    assert body["status"] == "cancelled"
    assert body["cancel_reason"] == "student"
    assert body["ticket"]["is_valid"] is False
    # the freed seat can be taken by someone else
    assert register(client, STUDENT2, FULL_SOON).status_code == 201


def test_student_can_register_again_after_cancelling(client):
    first = register(client, STUDENT).json()
    client.post(f"/api/v1/registrations/{first['id']}/cancel", headers=STUDENT)
    again = register(client, STUDENT)
    assert again.status_code == 201
    assert again.json()["ticket"]["ticket_code"] != first["ticket"]["ticket_code"]


def test_cancel_rules(client, event_gw):
    reg = register(client, STUDENT).json()
    url = f"/api/v1/registrations/{reg['id']}/cancel"
    assert client.post(url, headers=STUDENT2).status_code == 404  # not yours
    assert client.post(url, headers=STUDENT).status_code == 200
    assert client.post(url, headers=STUDENT).status_code == 409  # already cancelled
    # after the event has started, cancelling is no longer possible
    other = register(client, STUDENT2).json()
    event_gw.events[PUBLISHED] = _event(PUBLISHED, start=-0.5)
    late = client.post(f"/api/v1/registrations/{other['id']}/cancel", headers=STUDENT2)
    assert late.status_code == 400


def test_my_registrations_and_filters(client):
    a = register(client, STUDENT).json()
    register(client, STUDENT, FULL_SOON)
    client.post(f"/api/v1/registrations/{a['id']}/cancel", headers=STUDENT)
    mine = client.get("/api/v1/registrations/me", headers=STUDENT).json()
    assert len(mine) == 2
    confirmed = client.get(
        "/api/v1/registrations/me", params={"status_filter": "confirmed"}, headers=STUDENT
    ).json()
    assert [r["event_id"] for r in confirmed] == [FULL_SOON]
    for_event = client.get(
        "/api/v1/registrations/me", params={"event_id": PUBLISHED}, headers=STUDENT
    ).json()
    assert [r["status"] for r in for_event] == ["cancelled"]
    assert client.get("/api/v1/registrations/me", headers=STUDENT2).json() == []


def test_ticket_has_qr_for_owner_only(client):
    reg = register(client, STUDENT).json()
    url = f"/api/v1/registrations/{reg['id']}/ticket"
    assert client.get(url, headers=STUDENT2).status_code == 404
    ticket = client.get(url, headers=STUDENT).json()
    assert ticket["ticket_code"] == reg["ticket"]["ticket_code"]
    prefix = "data:image/png;base64,"
    assert ticket["qr_png_data_uri"].startswith(prefix)
    png = base64.b64decode(ticket["qr_png_data_uri"][len(prefix) :])
    assert png.startswith(b"\x89PNG")
    assert client.get(url, headers=ADMIN).status_code == 200


def test_seats(client):
    register(client, STUDENT)
    seats = client.get(f"/api/v1/events/{PUBLISHED}/seats", headers=STUDENT2).json()
    assert seats == {
        "event_id": PUBLISHED,
        "capacity": 50,
        "registered": 1,
        "seats_left": 49,
        "is_full": False,
    }


def test_organisers_see_attendees_with_names(client):
    register(client, STUDENT)
    register(client, STUDENT2)
    url = f"/api/v1/events/{PUBLISHED}/registrations"
    assert client.get(url, headers=STUDENT).status_code == 403
    assert client.get(url, headers=OTHER_LEADER).status_code == 403
    attendees = client.get(url, headers=LEADER).json()
    assert [a["student_name"] for a in attendees] == ["Student 30", "Student 31"]
    assert client.get(url, headers=ADMIN).status_code == 200


def test_normalize_manual_ticket_code():
    assert normalize_ticket_code(" k7qx 9mpa-3trz ") == "K7QX-9MPA-3TRZ"


# ------------------------------------------------------------------ concurrency


def _student(user_id: int) -> CurrentUser:
    token, _ = create_access_token(user_id, "student", f"s{user_id}@example.edu")
    return CurrentUser(id=user_id, email="", role=GlobalRole.STUDENT, token=token)


def _race(event_id: int, user_ids: list[int], gateway: FakeEventGateway) -> list[str]:
    barrier = threading.Barrier(len(user_ids))

    def attempt(user_id: int) -> str:
        with db.session() as session:
            barrier.wait()
            try:
                register_service(session, gateway, _student(user_id), event_id)
                return "ok"
            except BadRequestError:
                return "full"
            except ConflictError:
                return "duplicate"

    with ThreadPoolExecutor(max_workers=len(user_ids)) as pool:
        return list(pool.map(attempt, user_ids))


def test_concurrent_registrations_never_exceed_capacity():
    """10 students race for 3 seats: exactly 3 get in."""
    gateway = FakeEventGateway()
    gateway.events[PUBLISHED] = _event(PUBLISHED, capacity=3)
    results = _race(PUBLISHED, list(range(500, 510)), gateway)
    assert results.count("ok") == 3
    assert results.count("full") == 7


def test_concurrent_duplicate_clicks_register_once():
    """The same student submitting 5 times at once gets exactly one seat."""
    results = _race(PUBLISHED, [600] * 5, FakeEventGateway())
    assert results.count("ok") == 1
    assert results.count("duplicate") == 4
