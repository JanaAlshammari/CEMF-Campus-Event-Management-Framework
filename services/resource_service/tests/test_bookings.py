"""Tests for atomic booking, cancellation, rescheduling and the admin booking overview."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from sqlalchemy.exc import IntegrityError

from services.resource_service.database import db
from services.resource_service.models import BookingStatus, ResourceBooking
from services.resource_service.schemas.resources import BookingCreate
from services.resource_service.services.bookings import create_booking
from services.resource_service.tests.conftest import ADMIN_ID, STUDENT_ID, at, booking_body
from shared.errors import ConflictError
from shared.testing import SERVICE_KEY_HEADERS, bearer

INTERNAL = "/api/v1/internal"


def _book(client, resource_id, start, end, event_id=100):
    return client.post(
        f"{INTERNAL}/bookings",
        headers=SERVICE_KEY_HEADERS,
        json=booking_body(resource_id, start, end, event_id),
    )


def test_booking_succeeds(client, make_resource):
    resource = make_resource(name="Lab 7")
    response = _book(client, resource.id, 1, 3)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "confirmed"
    assert body["resource_name"] == "Lab 7"


@pytest.mark.parametrize(
    ("start", "end"),
    [(1, 3), (2, 4), (0, 2), (1.5, 2.5), (0, 5)],  # identical, overlapping, inside, covering
)
def test_overlapping_booking_returns_409(client, make_resource, start, end):
    resource = make_resource()
    assert _book(client, resource.id, 1, 3, event_id=1).status_code == 201
    response = _book(client, resource.id, start, end, event_id=2)
    assert response.status_code == 409
    assert "already booked" in response.json()["detail"]


def test_back_to_back_bookings_are_allowed(client, make_resource):
    resource = make_resource()
    assert _book(client, resource.id, 1, 3, event_id=1).status_code == 201
    assert _book(client, resource.id, 3, 5, event_id=2).status_code == 201
    assert _book(client, resource.id, 0, 1, event_id=3).status_code == 201


def test_different_resources_do_not_conflict(client, make_resource):
    a, b = make_resource(), make_resource()
    assert _book(client, a.id, 1, 3, event_id=1).status_code == 201
    assert _book(client, b.id, 1, 3, event_id=2).status_code == 201


def test_booking_rules(client, make_resource):
    resource = make_resource()
    inactive = make_resource(is_active=False)
    assert _book(client, resource.id, -200, -199).status_code == 400  # in the past
    assert _book(client, inactive.id, 1, 2).status_code == 400
    assert _book(client, 9999, 1, 2).status_code == 404
    assert _book(client, resource.id, 3, 1).status_code == 400  # end before start


def test_internal_booking_requires_service_key(client, make_resource):
    resource = make_resource()
    body = booking_body(resource.id, 1, 2)
    assert client.post(f"{INTERNAL}/bookings", json=body).status_code == 403
    admin = bearer(ADMIN_ID, "admin")
    assert client.post(f"{INTERNAL}/bookings", json=body, headers=admin).status_code == 403


def test_concurrent_requests_never_double_book(make_resource):
    """8 simultaneous requests for the same slot: exactly one wins, the rest get 409."""
    resource = make_resource()
    attempts = 8
    barrier = threading.Barrier(attempts)

    def attempt(event_id: int) -> str:
        data = BookingCreate.model_validate(booking_body(resource.id, 1, 3, event_id))
        with db.session() as session:
            barrier.wait()  # release all threads at the same moment
            try:
                create_booking(session, data)
                return "ok"
            except ConflictError:
                return "conflict"

    with ThreadPoolExecutor(max_workers=attempts) as pool:
        results = list(pool.map(attempt, range(1, attempts + 1)))

    assert results.count("ok") == 1
    assert results.count("conflict") == attempts - 1


def test_database_constraint_blocks_overlap_even_without_service_checks(make_resource, session):
    """The exclusion constraint rejects overlaps written straight to the table."""
    resource = make_resource()
    common = {"resource_id": resource.id, "club_id": 1, "booked_by_user_id": 1}
    confirmed = BookingStatus.CONFIRMED
    session.add(
        ResourceBooking(event_id=1, start_time=at(1), end_time=at(3), status=confirmed, **common)
    )
    session.commit()
    session.add(
        ResourceBooking(event_id=2, start_time=at(2), end_time=at(4), status=confirmed, **common)
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    # a cancelled booking does not block the slot
    session.add(
        ResourceBooking(
            event_id=3,
            start_time=at(2),
            end_time=at(4),
            status=BookingStatus.CANCELLED,
            **common,
        )
    )
    session.commit()


def test_cancel_frees_the_slot(client, make_resource):
    resource = make_resource()
    booking = _book(client, resource.id, 1, 3, event_id=1).json()
    cancel = client.post(
        f"{INTERNAL}/events/1/bookings/{booking['id']}/cancel", headers=SERVICE_KEY_HEADERS
    )
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"
    assert _book(client, resource.id, 1, 3, event_id=2).status_code == 201


def test_cancel_checks_event_ownership(client, make_resource):
    resource = make_resource()
    booking = _book(client, resource.id, 1, 3, event_id=1).json()
    response = client.post(
        f"{INTERNAL}/events/2/bookings/{booking['id']}/cancel", headers=SERVICE_KEY_HEADERS
    )
    assert response.status_code == 404


def test_cancel_all_event_bookings(client, make_resource):
    a, b, other = make_resource(), make_resource(), make_resource()
    _book(client, a.id, 1, 3, event_id=1)
    _book(client, b.id, 1, 3, event_id=1)
    _book(client, other.id, 1, 3, event_id=2)
    result = client.post(f"{INTERNAL}/events/1/bookings/cancel", headers=SERVICE_KEY_HEADERS)
    assert result.json() == {"cancelled": 2}
    remaining = client.get(f"{INTERNAL}/events/2/bookings", headers=SERVICE_KEY_HEADERS).json()
    assert [r["status"] for r in remaining] == ["confirmed"]
    # cancelling again is harmless
    again = client.post(f"{INTERNAL}/events/1/bookings/cancel", headers=SERVICE_KEY_HEADERS)
    assert again.json() == {"cancelled": 0}


def test_reschedule_moves_all_bookings(client, make_resource):
    a, b = make_resource(), make_resource()
    _book(client, a.id, 1, 3, event_id=1)
    _book(client, b.id, 1, 3, event_id=1)
    window = {"start_time": at(10).isoformat(), "end_time": at(12).isoformat()}
    response = client.post(
        f"{INTERNAL}/events/1/bookings/reschedule", headers=SERVICE_KEY_HEADERS, json=window
    )
    assert response.status_code == 200
    assert all(datetime.fromisoformat(r["start_time"]) == at(10) for r in response.json())


def test_reschedule_is_all_or_nothing(client, make_resource):
    a, b = make_resource(), make_resource()
    _book(client, a.id, 1, 3, event_id=1)
    _book(client, b.id, 1, 3, event_id=1)
    _book(client, b.id, 10, 12, event_id=2)  # b is busy at the new time
    window = {"start_time": at(10).isoformat(), "end_time": at(12).isoformat()}
    response = client.post(
        f"{INTERNAL}/events/1/bookings/reschedule", headers=SERVICE_KEY_HEADERS, json=window
    )
    assert response.status_code == 409
    unchanged = client.get(f"{INTERNAL}/events/1/bookings", headers=SERVICE_KEY_HEADERS).json()
    assert all(datetime.fromisoformat(r["start_time"]) == at(1) for r in unchanged)


def test_reschedule_can_overlap_its_own_old_time(client, make_resource):
    resource = make_resource()
    _book(client, resource.id, 1, 3, event_id=1)
    window = {"start_time": at(2).isoformat(), "end_time": at(4).isoformat()}
    response = client.post(
        f"{INTERNAL}/events/1/bookings/reschedule", headers=SERVICE_KEY_HEADERS, json=window
    )
    assert response.status_code == 200


def test_admin_booking_overview_and_cancel(client, make_resource):
    resource = make_resource()
    booking = _book(client, resource.id, 1, 3, event_id=1).json()
    admin = bearer(ADMIN_ID, "admin")
    student = bearer(STUDENT_ID)
    assert client.get("/api/v1/bookings", headers=student).status_code == 403
    listed = client.get("/api/v1/bookings", headers=admin, params={"resource_id": resource.id})
    assert [b["id"] for b in listed.json()] == [booking["id"]]
    cancel = client.post(f"/api/v1/bookings/{booking['id']}/cancel", headers=admin)
    assert cancel.json()["status"] == "cancelled"
