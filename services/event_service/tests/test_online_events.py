"""Tests for online events and their meeting link."""

from services.event_service.tests.conftest import (
    ADMIN,
    FUTURE,
    LEADER,
    OTHER_LEADER,
    STUDENT,
    STUDENT_ID,
    at,
    event_body,
)

EVENTS = "/api/v1/events"
LINK = "https://meet.example.com/cemf-python"


def online_body(**overrides):
    return event_body(**{"mode": "online", "meeting_url": LINK, "location": "Online", **overrides})


def test_online_event_needs_a_valid_meeting_link(client):
    assert client.post(EVENTS, headers=LEADER, json=event_body(mode="online")).status_code == 400
    bad = client.post(EVENTS, headers=LEADER, json=online_body(meeting_url="meet.example.com"))
    assert bad.status_code == 400
    created = client.post(EVENTS, headers=LEADER, json=online_body())
    assert created.status_code == 201
    body = created.json()
    assert body["mode"] == "online" and body["has_meeting_link"] is True
    assert "meeting_url" not in body  # never in the event itself


def test_in_person_events_drop_any_link(client):
    created = client.post(EVENTS, headers=LEADER, json=event_body(meeting_url=LINK)).json()
    assert created["mode"] == "in_person" and created["has_meeting_link"] is False


def test_meeting_link_only_for_organisers_and_registered_students(client, registration_gw):
    event = client.post(EVENTS, headers=LEADER, json=online_body()).json()
    client.post(f"{EVENTS}/{event['id']}/publish", headers=LEADER)
    url = f"{EVENTS}/{event['id']}/meeting-link"

    assert client.get(url, headers=LEADER).json()["meeting_url"] == LINK
    assert client.get(url, headers=ADMIN).status_code == 200
    denied = client.get(url, headers=STUDENT)
    assert denied.status_code == 403 and denied.json()["reason"] == "not_registered"
    assert client.get(url, headers=OTHER_LEADER).status_code == 403

    registration_gw.registered_users.add((event["id"], STUDENT_ID))
    assert client.get(url, headers=STUDENT).json()["meeting_url"] == LINK


def test_switching_modes_on_edit(client):
    event = client.post(EVENTS, headers=LEADER, json=event_body()).json()
    url = f"{EVENTS}/{event['id']}"
    needs_link = client.patch(url, headers=LEADER, json={"mode": "online"})
    assert needs_link.status_code == 400 and needs_link.json()["reason"] == "meeting_url_required"
    online = client.patch(url, headers=LEADER, json={"mode": "online", "meeting_url": LINK}).json()
    assert online["mode"] == "online" and online["has_meeting_link"]
    back = client.patch(url, headers=LEADER, json={"mode": "in_person"}).json()
    assert back["mode"] == "in_person" and back["has_meeting_link"] is False
    in_person = client.get(f"{url}/meeting-link", headers=LEADER)
    assert in_person.status_code == 404 and in_person.json()["reason"] == "no_meeting_link"


def test_lists_show_the_mode(client, make_event):
    make_event(start=FUTURE + 5)
    client.post(
        EVENTS,
        headers=LEADER,
        json=online_body(
            start_time=at(FUTURE + 30).isoformat(), end_time=at(FUTURE + 31).isoformat()
        ),
    )
    items = client.get(f"{EVENTS}?include_unpublished=true&club_id=10", headers=LEADER).json()[
        "items"
    ]
    assert {e["mode"] for e in items} == {"in_person", "online"}


def test_online_events_have_unlimited_seats_by_default(client, registration_gw):
    body = online_body()
    body.pop("capacity")
    created = client.post(EVENTS, headers=LEADER, json=body)
    assert created.status_code == 201 and created.json()["capacity"] is None
    url = f"{EVENTS}/{created.json()['id']}"
    limited = client.patch(url, headers=LEADER, json={"capacity": 30})
    assert limited.json()["capacity"] == 30
    assert ("set_capacity", created.json()["id"], 30) in registration_gw.calls
    unlimited = client.patch(url, headers=LEADER, json={"capacity": None}).json()
    assert unlimited["capacity"] is None
    # an unlimited event can also move in person (in-person events may be unlimited too)
    in_person = client.patch(url, headers=LEADER, json={"mode": "in_person"})
    assert in_person.status_code == 200 and in_person.json()["capacity"] is None


def test_in_person_events_can_have_unlimited_seats(client, registration_gw):
    body = event_body()
    body.pop("capacity")
    created = client.post(EVENTS, headers=LEADER, json=body)
    assert created.status_code == 201 and created.json()["capacity"] is None
    explicit = client.post(EVENTS, headers=LEADER, json={**event_body(), "capacity": None})
    assert explicit.status_code == 201 and explicit.json()["capacity"] is None
    url = f"{EVENTS}/{created.json()['id']}"
    limited = client.patch(url, headers=LEADER, json={"capacity": 40})
    assert limited.json()["capacity"] == 40
    back = client.patch(url, headers=LEADER, json={"capacity": None})
    assert back.status_code == 200 and back.json()["capacity"] is None
    assert ("set_capacity", created.json()["id"], None) in registration_gw.calls
