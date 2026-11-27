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
