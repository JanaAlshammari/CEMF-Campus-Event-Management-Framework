"""Tests for the internal endpoints used by the Event service."""

from services.registration_service.tests.conftest import (
    FULL_SOON,
    PUBLISHED,
    STUDENT,
    STUDENT2,
    register,
)
from shared.testing import SERVICE_KEY_HEADERS


def test_cascade_cancel_invalidates_all_tickets(client):
    register(client, STUDENT)
    register(client, STUDENT2)
    register(client, STUDENT, FULL_SOON)  # another event stays untouched
    url = f"/api/v1/internal/events/{PUBLISHED}/registrations/cancel"
    assert client.post(url).status_code == 403
    response = client.post(url, headers=SERVICE_KEY_HEADERS)
    assert response.json() == {"cancelled": 2}

    mine = client.get("/api/v1/registrations/me", headers=STUDENT).json()
    by_event = {r["event_id"]: r for r in mine}
    assert by_event[PUBLISHED]["status"] == "cancelled"
    assert by_event[PUBLISHED]["cancel_reason"] == "event_cancelled"
    assert by_event[PUBLISHED]["ticket"]["is_valid"] is False
    assert by_event[FULL_SOON]["status"] == "confirmed"
    # repeating the cascade is harmless
    assert client.post(url, headers=SERVICE_KEY_HEADERS).json() == {"cancelled": 0}


def test_set_capacity(client):
    register(client, STUDENT)
    register(client, STUDENT2)
    url = f"/api/v1/internal/events/{PUBLISHED}/capacity"
    ok = client.put(url, headers=SERVICE_KEY_HEADERS, json={"capacity": 2})
    assert ok.status_code == 200
    assert ok.json()["registered"] == 2
    too_small = client.put(url, headers=SERVICE_KEY_HEADERS, json={"capacity": 1})
    assert too_small.status_code == 409
    assert "2 students are already registered" in too_small.json()["detail"]
    assert client.put(url, json={"capacity": 5}).status_code == 403


def test_seat_limit_set_here_is_enforced_and_shown(client):
    """After the Event service sets capacity 1, the 2nd student is turned away,
    even though the (fake) Event service still reports capacity 50."""
    client.put(
        f"/api/v1/internal/events/{PUBLISHED}/capacity",
        headers=SERVICE_KEY_HEADERS,
        json={"capacity": 1},
    )
    assert register(client, STUDENT).status_code == 201
    full = register(client, STUDENT2)
    assert full.status_code == 400 and full.json()["detail"] == "This event is full"
    seats = client.get(f"/api/v1/events/{PUBLISHED}/seats", headers=STUDENT).json()
    assert seats["capacity"] == 1 and seats["is_full"] is True


def test_no_registration_after_cancellation_cascade(client):
    """The cascade closes the event's seats, so a registration can't slip in before the
    Event service marks the event cancelled (the fake still says 'published')."""
    client.post(
        f"/api/v1/internal/events/{PUBLISHED}/registrations/cancel", headers=SERVICE_KEY_HEADERS
    )
    late = register(client, STUDENT)
    assert late.status_code == 400
    assert late.json()["detail"] == "This event has been cancelled"


def test_registrants_lists_confirmed_registrations_with_tickets(client):
    first = register(client, STUDENT).json()
    second = register(client, STUDENT2).json()
    register(client, STUDENT, FULL_SOON)  # another event
    client.post(f"/api/v1/registrations/{second['id']}/cancel", headers=STUDENT2)

    url = f"/api/v1/internal/events/{PUBLISHED}/registrants"
    assert client.get(url).status_code == 403
    rows = client.get(url, headers=SERVICE_KEY_HEADERS).json()
    assert [r["registration_id"] for r in rows] == [first["id"]]
    assert rows[0]["ticket_code"] == first["ticket"]["ticket_code"]
    assert rows[0]["checked_in_at"] is None


def test_is_registered_checks_confirmed_registrations(client):
    mine = register(client, STUDENT).json()
    url = f"/api/v1/internal/events/{PUBLISHED}/registrations/{mine['user_id']}"
    assert client.get(url).status_code == 403
    assert client.get(url, headers=SERVICE_KEY_HEADERS).json()["registered"] is True
    client.post(f"/api/v1/registrations/{mine['id']}/cancel", headers=STUDENT)
    assert client.get(url, headers=SERVICE_KEY_HEADERS).json()["registered"] is False
    other = f"/api/v1/internal/events/{PUBLISHED}/registrations/999"
    assert client.get(other, headers=SERVICE_KEY_HEADERS).json()["registered"] is False


def test_unlimited_events_are_never_full(client):
    from services.registration_service.tests.conftest import UNLIMITED

    assert register(client, STUDENT, UNLIMITED).status_code == 201
    assert register(client, STUDENT2, UNLIMITED).status_code == 201
    seats = client.get(f"/api/v1/events/{UNLIMITED}/seats", headers=STUDENT).json()
    assert seats["capacity"] is None and seats["seats_left"] is None
    assert seats["registered"] == 2 and seats["is_full"] is False
    # a limit can be set later (not below the registrations), and removed again
    url = f"/api/v1/internal/events/{UNLIMITED}/capacity"
    assert client.put(url, headers=SERVICE_KEY_HEADERS, json={"capacity": 1}).status_code == 409
    assert client.put(url, headers=SERVICE_KEY_HEADERS, json={"capacity": 2}).status_code == 200
    assert register(client, bearer_for(32), UNLIMITED).status_code == 400  # now full
    assert (
        client.put(url, headers=SERVICE_KEY_HEADERS, json={"capacity": None}).json()["capacity"]
        is None
    )
    assert register(client, bearer_for(32), UNLIMITED).status_code == 201


def bearer_for(user_id):
    from shared.testing import bearer

    return bearer(user_id)
