"""Tests for booking resources through events, and for the REST gateways themselves."""

import json
from datetime import timedelta

import httpx

from services.event_service.models import Event, EventStatus
from services.event_service.services.gateways import ClubGateway, ResourceGateway
from services.event_service.tests.conftest import (
    ADMIN,
    CLUB_ID,
    LEADER,
    LEADER_ID,
    OTHER_LEADER,
    STUDENT,
)
from shared.auth import ClubRole
from shared.database import utcnow
from shared.errors import ConflictError
from shared.service_client import ServiceClient
from shared.testing import bearer

VP_ID = 22

EVENTS = "/api/v1/events"


def test_leader_requests_resource_with_default_setup_and_cleanup(client, make_event, resource_gw):
    event = make_event()
    response = client.post(
        f"{EVENTS}/{event.id}/bookings", headers=LEADER, json={"resource_id": 5, "notes": "Stage"}
    )
    assert response.status_code == 201
    assert response.json()["resource_id"] == 5
    assert response.json()["status"] == "pending"  # waits for an admin
    half_hour = timedelta(minutes=30)
    slot = (event.start_time - half_hour, event.end_time + half_hour)
    assert ("book", event.id, 5, *slot) in resource_gw.calls
    assert resource_gw.last_book == {"quantity": 1, "auto_approve": False, "user_id": LEADER_ID}


def test_custom_slot_and_quantity(client, make_event, resource_gw):
    event = make_event()
    start = event.start_time - timedelta(hours=1)
    end = event.end_time + timedelta(minutes=15)
    body = {
        "resource_id": 7,
        "quantity": 4,
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    response = client.post(f"{EVENTS}/{event.id}/bookings", headers=LEADER, json=body)
    assert response.status_code == 201, response.text
    assert ("book", event.id, 7, start, end) in resource_gw.calls
    assert resource_gw.last_book["quantity"] == 4


def test_slot_must_cover_the_event_with_reasonable_buffers(client, make_event):
    event = make_event()
    url = f"{EVENTS}/{event.id}/bookings"

    def slot(start, end):
        return {"resource_id": 5, "start_time": start.isoformat(), "end_time": end.isoformat()}

    late_start = slot(event.start_time + timedelta(minutes=10), event.end_time)
    r = client.post(url, headers=LEADER, json=late_start)
    assert r.status_code == 400 and r.json()["reason"] == "slot_must_cover_event"
    early_end = slot(event.start_time, event.end_time - timedelta(minutes=1))
    assert client.post(url, headers=LEADER, json=early_end).json()["reason"] == (
        "slot_must_cover_event"
    )
    long_setup = slot(event.start_time - timedelta(hours=7), event.end_time)
    r = client.post(url, headers=LEADER, json=long_setup)
    assert r.status_code == 400 and r.json()["reason"] == "buffer_too_long"
    assert (
        client.post(url, headers=LEADER, json={"resource_id": 5, "quantity": 0}).status_code == 400
    )


def test_admin_requests_are_approved_at_once(client, make_event, resource_gw):
    event = make_event()
    r = client.post(f"{EVENTS}/{event.id}/bookings", headers=ADMIN, json={"resource_id": 5})
    assert r.status_code == 201 and r.json()["status"] == "confirmed"
    assert resource_gw.last_book["auto_approve"] is True


def test_vice_president_books_like_the_president(client, make_event, club_gw, resource_gw):
    club_gw.roles[(VP_ID, CLUB_ID)] = ClubRole.VICE_PRESIDENT
    event = make_event()
    r = client.post(f"{EVENTS}/{event.id}/bookings", headers=bearer(VP_ID), json={"resource_id": 5})
    assert r.status_code == 201


def test_club_bookings_list_with_event_titles(client, make_event):
    event = make_event(title="Robot demo")
    client.post(f"{EVENTS}/{event.id}/bookings", headers=LEADER, json={"resource_id": 5})
    r = client.get(f"/api/v1/clubs/{CLUB_ID}/bookings", headers=LEADER)
    assert r.status_code == 200
    [booking] = r.json()
    assert booking["event_title"] == "Robot demo" and booking["status"] == "pending"
    assert client.get(f"/api/v1/clubs/{CLUB_ID}/bookings", headers=STUDENT).status_code == 403
    assert client.get(f"/api/v1/clubs/{CLUB_ID}/bookings", headers=OTHER_LEADER).status_code == 403


def test_booking_conflict_returns_409(client, make_event, resource_gw):
    event = make_event()
    resource_gw.fail_with = ConflictError("Main Hall is already booked from 10:00 to 12:00")
    response = client.post(f"{EVENTS}/{event.id}/bookings", headers=LEADER, json={"resource_id": 5})
    assert response.status_code == 409
    assert "already booked" in response.json()["detail"]


def test_only_organisers_manage_bookings(client, make_event):
    event = make_event()
    url = f"{EVENTS}/{event.id}/bookings"
    assert client.post(url, headers=STUDENT, json={"resource_id": 5}).status_code == 403
    assert client.post(url, headers=OTHER_LEADER, json={"resource_id": 5}).status_code == 403
    assert client.get(url, headers=STUDENT).status_code == 403


def test_cannot_book_for_cancelled_or_finished_event(client, make_event):
    cancelled = make_event(status=EventStatus.CANCELLED)
    finished = make_event(start=-5, hours=2)
    body = {"resource_id": 5}
    assert (
        client.post(f"{EVENTS}/{cancelled.id}/bookings", headers=LEADER, json=body).status_code
        == 409
    )
    assert (
        client.post(f"{EVENTS}/{finished.id}/bookings", headers=LEADER, json=body).status_code
        == 400
    )


def test_list_and_cancel_event_booking(client, make_event):
    event = make_event()
    booking = client.post(
        f"{EVENTS}/{event.id}/bookings", headers=LEADER, json={"resource_id": 5}
    ).json()
    listed = client.get(f"{EVENTS}/{event.id}/bookings", headers=LEADER).json()
    assert [b["id"] for b in listed] == [booking["id"]]
    cancelled = client.post(f"{EVENTS}/{event.id}/bookings/{booking['id']}/cancel", headers=LEADER)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"


def test_unknown_event_is_404(client):
    assert client.get(f"{EVENTS}/999", headers=LEADER).status_code == 404
    assert (
        client.post(f"{EVENTS}/999/bookings", headers=LEADER, json={"resource_id": 1}).status_code
        == 404
    )


# ------------------------------------------------------------------ gateways (HTTP contract)


def test_resource_gateway_sends_internal_booking_request():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("X-Service-Key")
        seen["body"] = json.loads(request.content)
        body = {
            "id": 7,
            "resource_id": 3,
            "resource_name": "Hall",
            "event_id": 9,
            "start_time": seen["body"]["start_time"],
            "end_time": seen["body"]["end_time"],
            "status": "confirmed",
            "notes": None,
            "created_at": utcnow().isoformat(),
            "cancelled_at": None,
            "club_id": CLUB_ID,
            "booked_by_user_id": 21,
        }
        return httpx.Response(201, json=body)

    gateway = ResourceGateway(
        ServiceClient("http://resource", "Resource", transport=httpx.MockTransport(handler))
    )
    start = utcnow() + timedelta(days=3)
    event = Event(id=9, club_id=CLUB_ID, start_time=start, end_time=start + timedelta(hours=2))
    booking = gateway.book(event, resource_id=3, user_id=21, notes=None)

    assert seen["url"] == "http://resource/api/v1/internal/bookings"
    assert seen["key"] == "test-internal-service-key"
    assert seen["body"]["event_id"] == 9 and seen["body"]["club_id"] == CLUB_ID
    assert booking.id == 7


def test_club_gateway_forwards_user_token():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/api/v1/clubs/{CLUB_ID}/access"
        assert request.headers["Authorization"] == "Bearer user-token"
        return httpx.Response(
            200,
            json={
                "club_id": CLUB_ID,
                "club_name": "Computer Science Club",
                "user_id": 21,
                "global_role": "student",
                "club_is_active": True,
                "membership_status": "accepted",
                "club_role": "committee_leader",
                "can_manage_events": True,
                "can_manage_club": False,
            },
        )

    gateway = ClubGateway(
        ServiceClient("http://club", "Club", transport=httpx.MockTransport(handler))
    )
    access = gateway.get_access(CLUB_ID, "user-token")
    assert access.can_manage_events is True


def test_resource_errors_keep_their_reason():
    """A 409 from the Resource service reaches the client with its `reason` code."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            409,
            json={"detail": "Only 1 of 4 Projector are free", "reason": "insufficient_quantity"},
        )

    gateway = ResourceGateway(
        ServiceClient("http://resource", "Resource", transport=httpx.MockTransport(handler))
    )
    start = utcnow() + timedelta(days=3)
    event = Event(id=9, club_id=CLUB_ID, start_time=start, end_time=start + timedelta(hours=2))
    try:
        gateway.book(event, resource_id=3, user_id=21, notes=None, quantity=3)
    except ConflictError as exc:
        assert exc.reason == "insufficient_quantity"
        assert "Only 1 of 4" in exc.message
    else:  # pragma: no cover
        raise AssertionError("expected a ConflictError")
