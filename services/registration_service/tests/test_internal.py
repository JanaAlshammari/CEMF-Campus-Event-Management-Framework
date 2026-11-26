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


def test_capacity_check(client):
    register(client, STUDENT)
    register(client, STUDENT2)
    url = f"/api/v1/internal/events/{PUBLISHED}/capacity-check"
    ok = client.post(url, headers=SERVICE_KEY_HEADERS, json={"capacity": 2})
    assert ok.status_code == 200
    assert ok.json()["registered"] == 2
    too_small = client.post(url, headers=SERVICE_KEY_HEADERS, json={"capacity": 1})
    assert too_small.status_code == 409
    assert "2 students are already registered" in too_small.json()["detail"]
    assert client.post(url, json={"capacity": 5}).status_code == 403
