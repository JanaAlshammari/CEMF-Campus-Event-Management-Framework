"""Booking requests and admin approval, equipment quantities, time slots with setup and
clean-up, the schedule view and inventory rules."""

from datetime import datetime, timedelta

from services.resource_service.models import ResourceType
from services.resource_service.tests.conftest import ADMIN_ID, STUDENT_ID, at, booking_body
from shared.testing import SERVICE_KEY_HEADERS, bearer

API = "/api/v1"
INTERNAL = f"{API}/internal"
ADMIN = bearer(ADMIN_ID, "admin")
STUDENT = bearer(STUDENT_ID)


def _request(client, resource_id, start, end, event_id=100, quantity=1, auto_approve=False):
    body = booking_body(
        resource_id, start, end, event_id, quantity=quantity, auto_approve=auto_approve
    )
    return client.post(f"{INTERNAL}/bookings", headers=SERVICE_KEY_HEADERS, json=body)


def _approve(client, booking_id, note=None, headers=ADMIN):
    body = {"note": note} if note else None
    return client.post(f"{API}/bookings/{booking_id}/approve", headers=headers, json=body)


def _reject(client, booking_id, note=None):
    body = {"note": note} if note else None
    return client.post(f"{API}/bookings/{booking_id}/reject", headers=ADMIN, json=body)


# ---------------------------------------------------------------- approval workflow


def test_requests_wait_for_approval_and_the_club_is_notified(client, make_resource, club_gw):
    room = make_resource(name="Main Hall")
    pending = _request(client, room.id, 1, 3).json()
    assert pending["status"] == "pending" and pending["decided_at"] is None

    queue = client.get(f"{API}/bookings", headers=ADMIN, params={"status_filter": "pending"})
    assert [b["id"] for b in queue.json()] == [pending["id"]]

    approved = _approve(client, pending["id"], note="Keys at the front desk")
    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] == "confirmed" and body["decided_by_user_id"] == ADMIN_ID
    assert body["decision_note"] == "Keys at the front desk"
    [notice] = club_gw.decisions
    assert notice["club_id"] == 10 and notice["approved"] is True
    assert notice["booked_by_user_id"] == 5 and notice["resource_name"] == "Main Hall"


def test_pending_requests_do_not_hold_the_slot_but_approval_checks_again(client, make_resource):
    room = make_resource()
    first = _request(client, room.id, 1, 3, event_id=1).json()
    second = _request(client, room.id, 2, 4, event_id=2)
    assert second.status_code == 201  # both clubs may ask for the same time
    assert _approve(client, first["id"]).status_code == 200
    late = _approve(client, second.json()["id"])
    assert late.status_code == 409 and late.json()["reason"] == "resource_busy"
    # once approved, the slot refuses new overlapping requests straight away
    r = _request(client, room.id, 2.5, 3.5, event_id=3)
    assert r.status_code == 409 and r.json()["reason"] == "resource_busy"


def test_reject_with_a_note(client, make_resource, club_gw):
    room = make_resource()
    booking = _request(client, room.id, 1, 3).json()
    r = _reject(client, booking["id"], note="The hall is closed for maintenance")
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert club_gw.decisions[-1]["approved"] is False
    assert club_gw.decisions[-1]["note"] == "The hall is closed for maintenance"
    # decided requests can't be decided again
    again = _approve(client, booking["id"])
    assert again.status_code == 409 and again.json()["reason"] == "not_pending"
    assert _reject(client, booking["id"]).status_code == 409


def test_only_admins_decide(client, make_resource):
    booking = _request(client, make_resource().id, 1, 3).json()
    assert _approve(client, booking["id"], headers=STUDENT).status_code == 403
    r = client.post(f"{API}/bookings/{booking['id']}/reject", headers=STUDENT)
    assert r.status_code == 403
    assert _approve(client, 9999).status_code == 404


def test_a_failing_notification_does_not_undo_the_decision(client, make_resource, club_gw):
    club_gw.fails = True
    booking = _request(client, make_resource().id, 1, 3).json()
    r = _approve(client, booking["id"])
    assert r.status_code == 200 and r.json()["status"] == "confirmed"


def test_withdrawing_a_pending_request(client, make_resource):
    booking = _request(client, make_resource().id, 1, 3, event_id=7).json()
    r = client.post(
        f"{INTERNAL}/events/7/bookings/{booking['id']}/cancel", headers=SERVICE_KEY_HEADERS
    )
    assert r.json()["status"] == "cancelled"
    assert _approve(client, booking["id"]).status_code == 409


def test_one_request_per_resource_and_event(client, make_resource):
    room = make_resource()
    assert _request(client, room.id, 1, 3, event_id=1).status_code == 201
    r = _request(client, room.id, 5, 6, event_id=1)
    assert r.status_code == 409 and r.json()["reason"] == "already_requested"


# ---------------------------------------------------------------- time slots


def test_the_same_room_serves_several_events_in_one_day(client, make_resource):
    """Slots include setup and clean-up; the next event can start when a slot ends."""
    room = make_resource()
    morning = _request(client, room.id, 0.5, 3.5, event_id=1, auto_approve=True)  # 09:30-12:30
    afternoon = _request(client, room.id, 3.5, 6, event_id=2, auto_approve=True)  # 12:30-15:00
    evening = _request(client, room.id, 7, 9, event_id=3, auto_approve=True)
    assert [r.status_code for r in (morning, afternoon, evening)] == [201, 201, 201]
    clash = _request(client, room.id, 3, 4, event_id=4, auto_approve=True)
    assert clash.status_code == 409


def test_reschedule_keeps_setup_and_cleanup_time(client, make_resource):
    room = make_resource()
    _request(client, room.id, 0.5, 3.5, event_id=1)  # event 1-3 with 30 minutes each side
    body = {
        "start_time": at(10).isoformat(),
        "end_time": at(13).isoformat(),  # the event also gets an hour longer
        "previous_start_time": at(1).isoformat(),
        "previous_end_time": at(3).isoformat(),
    }
    r = client.post(
        f"{INTERNAL}/events/1/bookings/reschedule", headers=SERVICE_KEY_HEADERS, json=body
    )
    assert r.status_code == 200
    [moved] = r.json()
    assert datetime.fromisoformat(moved["start_time"]) == at(9.5)
    assert datetime.fromisoformat(moved["end_time"]) == at(13.5)
    assert moved["status"] == "pending"  # pending requests move too


# ---------------------------------------------------------------- equipment quantities


def test_equipment_units_are_shared_between_overlapping_slots(client, make_resource):
    projectors = make_resource(name="Projector", resource_type=ResourceType.EQUIPMENT, quantity=5)
    assert (
        _request(client, projectors.id, 1, 3, 1, quantity=3, auto_approve=True).status_code == 201
    )
    assert (
        _request(client, projectors.id, 2, 4, 2, quantity=2, auto_approve=True).status_code == 201
    )
    # 2-3: all 5 in use
    r = _request(client, projectors.id, 2.5, 3.5, 3, quantity=1, auto_approve=True)
    assert r.status_code == 409 and r.json()["reason"] == "insufficient_quantity"
    assert "Only 0 of 5" in r.json()["detail"]
    # 3-5: only the second booking (2 units) overlaps
    assert (
        _request(client, projectors.id, 3, 5, 4, quantity=3, auto_approve=True).status_code == 201
    )


def test_quantity_rules(client, make_resource):
    room = make_resource()
    mics = make_resource(name="Microphone", resource_type=ResourceType.EQUIPMENT, quantity=4)
    assert _request(client, room.id, 1, 2, quantity=2).status_code == 400  # venues: 1
    r = _request(client, mics.id, 1, 2, quantity=5)
    assert r.status_code == 400 and r.json()["reason"] == "insufficient_quantity"
    assert _request(client, mics.id, 1, 2, quantity=0).status_code == 400


def test_approval_rechecks_equipment_stock(client, make_resource):
    mics = make_resource(name="Microphone", resource_type=ResourceType.EQUIPMENT, quantity=4)
    a = _request(client, mics.id, 1, 3, 1, quantity=3).json()
    b = _request(client, mics.id, 1, 3, 2, quantity=3).json()
    assert _approve(client, a["id"]).status_code == 200
    r = _approve(client, b["id"])
    assert r.status_code == 409 and r.json()["reason"] == "insufficient_quantity"


# ---------------------------------------------------------------- browsing


def test_availability_shows_free_units_and_pending_requests(client, make_resource):
    mics = make_resource(name="Microphone", resource_type=ResourceType.EQUIPMENT, quantity=4)
    _request(client, mics.id, 1, 3, 1, quantity=3, auto_approve=True)
    _request(client, mics.id, 2, 4, 2, quantity=1)
    params = {"start_time": at(0).isoformat(), "end_time": at(5).isoformat(), "quantity": 2}
    r = client.get(f"{API}/resources/{mics.id}/availability", headers=STUDENT, params=params)
    body = r.json()
    assert (body["total_quantity"], body["available_quantity"], body["is_available"]) == (
        4,
        1,
        False,
    )
    assert [s["quantity"] for s in body["busy"]] == [3]
    assert [(s["status"], s["club_id"]) for s in body["pending"]] == [("pending", 10)]


def test_schedule_lists_venues_then_equipment_with_their_slots(client, make_resource):
    hall = make_resource(name="Hall")
    lab = make_resource(name="Lab", resource_type=ResourceType.LAB)
    cams = make_resource(name="Camera", resource_type=ResourceType.EQUIPMENT, quantity=3)
    make_resource(name="Old room", is_active=False)
    _request(client, hall.id, 1, 3, 1, auto_approve=True)
    _request(client, cams.id, 1, 3, 1, quantity=2)
    window = {"start_time": at(0).isoformat(), "end_time": at(24).isoformat()}
    items = client.get(f"{API}/resources/schedule", headers=STUDENT, params=window).json()
    assert [i["resource"]["name"] for i in items] == ["Hall", "Lab", "Camera"]
    by_name = {i["resource"]["name"]: i for i in items}
    assert [s["status"] for s in by_name["Hall"]["slots"]] == ["confirmed"]
    assert by_name["Hall"]["available_quantity"] == 0 and by_name["Lab"]["available_quantity"] == 1
    assert by_name["Camera"]["available_quantity"] == 3  # the request is still pending
    venues = client.get(
        f"{API}/resources/schedule", headers=STUDENT, params={**window, "venues": "true"}
    ).json()
    assert [i["resource"]["name"] for i in venues] == ["Hall", "Lab"]
    too_long = {"start_time": at(0).isoformat(), "end_time": at(24 * 40).isoformat()}
    assert (
        client.get(f"{API}/resources/schedule", headers=STUDENT, params=too_long).status_code == 400
    )
    assert lab.id


def test_search_free_resources_by_quantity(client, make_resource):
    cams = make_resource(name="Camera", resource_type=ResourceType.EQUIPMENT, quantity=3)
    make_resource(name="Hall")
    _request(client, cams.id, 1, 3, 1, quantity=1, auto_approve=True)
    params = {
        "available_from": at(1).isoformat(),
        "available_to": at(2).isoformat(),
        "venues": "false",
    }
    r = client.get(f"{API}/resources", headers=STUDENT, params=params).json()
    assert [(i["name"], i["available_quantity"]) for i in r["items"]] == [("Camera", 2)]
    r = client.get(f"{API}/resources", headers=STUDENT, params={**params, "quantity": 3}).json()
    assert r["items"] == [] and r["total"] == 0


def test_club_bookings_for_the_event_service(client, make_resource):
    room = make_resource()
    _request(client, room.id, 1, 3, 1)
    old = booking_body(room.id, 5, 6, 2)
    client.post(f"{INTERNAL}/bookings", headers=SERVICE_KEY_HEADERS, json=old)
    r = client.get(f"{INTERNAL}/clubs/10/bookings", headers=SERVICE_KEY_HEADERS)
    assert r.status_code == 200 and len(r.json()) == 2
    assert client.get(f"{INTERNAL}/clubs/99/bookings", headers=SERVICE_KEY_HEADERS).json() == []


# ---------------------------------------------------------------- inventory


def test_inventory_quantities(client, make_resource):
    r = client.post(
        f"{API}/resources",
        headers=ADMIN,
        json={"name": "Speaker", "resource_type": "equipment", "quantity": 6},
    )
    assert r.status_code == 201 and r.json()["quantity"] == 6 and not r.json()["is_venue"]
    speakers = r.json()
    r = client.post(
        f"{API}/resources",
        headers=ADMIN,
        json={"name": "Room 9", "resource_type": "room", "quantity": 2},
    )
    assert r.status_code == 400  # venues are booked whole

    _request(client, speakers["id"], 1, 3, 1, quantity=4, auto_approve=True)
    r = client.patch(f"{API}/resources/{speakers['id']}", headers=ADMIN, json={"quantity": 3})
    assert r.status_code == 409 and r.json()["reason"] == "quantity_in_use"
    r = client.patch(f"{API}/resources/{speakers['id']}", headers=ADMIN, json={"quantity": 4})
    assert r.status_code == 200 and r.json()["quantity"] == 4
    room = make_resource()
    r = client.patch(f"{API}/resources/{room.id}", headers=ADMIN, json={"quantity": 2})
    assert r.status_code == 400


def test_pending_requests_block_removing_a_resource(client, make_resource):
    room = make_resource()
    booking = _request(client, room.id, 1, 3).json()
    assert client.delete(f"{API}/resources/{room.id}", headers=ADMIN).status_code == 409
    _reject(client, booking["id"])
    assert client.delete(f"{API}/resources/{room.id}", headers=ADMIN).status_code == 204


def test_past_requests_cannot_be_approved(client, make_resource, session):
    from services.resource_service.models import ResourceBooking

    booking = _request(client, make_resource().id, 1, 3).json()
    row = session.get(ResourceBooking, booking["id"])
    row.start_time = at(0) - timedelta(days=8)
    session.commit()
    assert _approve(client, booking["id"]).status_code == 400
