"""Tests for Event <-> Registration interplay: cancellation cascade and capacity checks."""

from services.event_service.tests.conftest import FUTURE, LEADER, at
from shared.errors import ConflictError, ServiceUnavailableError

EVENTS = "/api/v1/events"


def test_cancel_releases_resources_then_registrations(client, make_event, resource_gw):
    event = make_event()
    response = client.post(f"{EVENTS}/{event.id}/cancel", headers=LEADER, json={})
    assert response.status_code == 200
    cascade = [c for c in resource_gw.calls if c[0] in ("cancel_all", "registrations_cancel_all")]
    assert cascade == [("cancel_all", event.id), ("registrations_cancel_all", event.id)]


def test_cancel_not_applied_when_registration_service_is_down(client, make_event, registration_gw):
    event = make_event()
    registration_gw.fail_with = ServiceUnavailableError("Registration service is unavailable")
    response = client.post(f"{EVENTS}/{event.id}/cancel", headers=LEADER, json={})
    assert response.status_code == 503
    assert client.get(f"{EVENTS}/{event.id}", headers=LEADER).json()["status"] == "published"
    # once the service is back, retrying the cancellation works
    registration_gw.fail_with = None
    assert client.post(f"{EVENTS}/{event.id}/cancel", headers=LEADER, json={}).status_code == 200


def test_lowering_capacity_is_checked(client, make_event, registration_gw):
    event = make_event()  # capacity 50
    registration_gw.registered = 30
    ok = client.patch(f"{EVENTS}/{event.id}", headers=LEADER, json={"capacity": 30})
    assert ok.status_code == 200
    assert ok.json()["capacity"] == 30
    assert ("set_capacity", event.id, 30) in registration_gw.calls


def test_capacity_below_registrations_is_rejected_and_restored(client, make_event, registration_gw):
    event = make_event()
    registration_gw.registered = 30
    response = client.patch(
        f"{EVENTS}/{event.id}", headers=LEADER, json={"capacity": 20, "title": "Renamed"}
    )
    assert response.status_code == 409
    assert "30 students are already registered" in response.json()["detail"]
    current = client.get(f"{EVENTS}/{event.id}", headers=LEADER).json()
    assert current["capacity"] == 50
    assert current["title"] == "Intro to AI"  # nothing else changed either


def test_raising_capacity_is_synced_to_registration(client, make_event, registration_gw):
    event = make_event()
    response = client.patch(f"{EVENTS}/{event.id}", headers=LEADER, json={"capacity": 80})
    assert response.status_code == 200
    assert ("set_capacity", event.id, 80) in registration_gw.calls


def test_unchanged_capacity_is_not_sent(client, make_event, registration_gw):
    event = make_event()
    client.patch(f"{EVENTS}/{event.id}", headers=LEADER, json={"title": "Renamed", "capacity": 50})
    assert not [c for c in registration_gw.calls if c[0] == "set_capacity"]


def test_failed_reschedule_restores_lowered_capacity(
    client, make_event, resource_gw, registration_gw
):
    event = make_event()
    registration_gw.registered = 5
    resource_gw.fail_with = ConflictError("Main Hall is already booked")
    response = client.patch(
        f"{EVENTS}/{event.id}",
        headers=LEADER,
        json={
            "capacity": 10,
            "start_time": at(FUTURE + 24).isoformat(),
            "end_time": at(FUTURE + 26).isoformat(),
        },
    )
    assert response.status_code == 409
    assert client.get(f"{EVENTS}/{event.id}", headers=LEADER).json()["capacity"] == 50
    # the seat limit already sent to the Registration service is put back
    capacity_calls = [c for c in registration_gw.calls if c[0] == "set_capacity"]
    assert capacity_calls == [("set_capacity", event.id, 10), ("set_capacity", event.id, 50)]
