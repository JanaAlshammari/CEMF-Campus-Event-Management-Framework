"""Tests for event creation, validation, visibility, editing, publishing and cancellation."""

from datetime import datetime

import pytest

from services.event_service.models import EventStatus
from services.event_service.tests.conftest import (
    ADMIN,
    CLUB_ID,
    FUTURE,
    INACTIVE_CLUB_ID,
    LEADER,
    LEADER_ID,
    OTHER_CLUB_ID,
    OTHER_LEADER,
    PRESIDENT,
    STUDENT,
    at,
    event_body,
)
from shared.errors import ConflictError, ServiceUnavailableError

EVENTS = "/api/v1/events"


# ------------------------------------------------------------------ create


@pytest.mark.parametrize("headers", [LEADER, PRESIDENT, ADMIN])
def test_organisers_create_draft_events(client, headers):
    response = client.post(EVENTS, headers=headers, json=event_body())
    assert response.status_code == 201
    assert response.json()["status"] == "draft"


def test_member_cannot_create_event(client):
    response = client.post(EVENTS, headers=STUDENT, json=event_body())
    assert response.status_code == 403


def test_leader_of_other_club_cannot_create_event(client):
    response = client.post(EVENTS, headers=OTHER_LEADER, json=event_body(club_id=CLUB_ID))
    assert response.status_code == 403


def test_unknown_or_inactive_club(client):
    assert client.post(EVENTS, headers=LEADER, json=event_body(club_id=999)).status_code == 404
    inactive = client.post(EVENTS, headers=LEADER, json=event_body(club_id=INACTIVE_CLUB_ID))
    assert inactive.status_code == 400


@pytest.mark.parametrize(
    "overrides",
    [
        {"start_time": at(-2).isoformat(), "end_time": at(-1).isoformat()},  # in the past
        {"end_time": at(FUTURE - 1).isoformat()},  # end before start
        {"end_time": at(FUTURE).isoformat()},  # end equals start
        {"title": ""},
        {"location": " "},
        {"capacity": 0},
        {"start_time": "2030-01-01T10:00:00", "end_time": "2030-01-01T12:00:00"},  # no timezone
    ],
)
def test_invalid_events_are_rejected_with_400(client, overrides):
    response = client.post(EVENTS, headers=LEADER, json=event_body(**overrides))
    assert response.status_code == 400


def test_missing_required_field_is_400(client):
    body = event_body()
    del body["description"]
    assert client.post(EVENTS, headers=LEADER, json=body).status_code == 400


def test_events_require_login(client):
    assert client.get(EVENTS).status_code == 401


# ------------------------------------------------------------------ visibility


def test_students_see_only_published_events(client, make_event):
    make_event(title="Published talk")
    make_event(status=EventStatus.DRAFT, title="Secret draft")
    make_event(status=EventStatus.CANCELLED, title="Cancelled talk")
    titles = [e["title"] for e in client.get(EVENTS, headers=STUDENT).json()["items"]]
    assert titles == ["Published talk"]


def test_draft_detail_hidden_from_students(client, make_event):
    draft = make_event(status=EventStatus.DRAFT)
    assert client.get(f"{EVENTS}/{draft.id}", headers=STUDENT).status_code == 404
    assert client.get(f"{EVENTS}/{draft.id}", headers=LEADER).status_code == 200
    assert client.get(f"{EVENTS}/{draft.id}", headers=ADMIN).status_code == 200
    assert client.get(f"{EVENTS}/{draft.id}", headers=OTHER_LEADER).status_code == 404


def test_cancelled_event_detail_is_visible(client, make_event):
    cancelled = make_event(status=EventStatus.CANCELLED)
    response = client.get(f"{EVENTS}/{cancelled.id}", headers=STUDENT)
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


def test_include_unpublished_rules(client, make_event):
    make_event(status=EventStatus.DRAFT)
    make_event()
    params = {"include_unpublished": True, "club_id": CLUB_ID}
    assert client.get(EVENTS, params=params, headers=STUDENT).status_code == 403
    assert client.get(EVENTS, params=params, headers=LEADER).json()["total"] == 2
    no_club = client.get(EVENTS, params={"include_unpublished": True}, headers=LEADER)
    assert no_club.status_code == 400
    admin = client.get(EVENTS, params={"include_unpublished": True}, headers=ADMIN)
    assert admin.json()["total"] == 2


def test_search_filters(client, make_event):
    make_event(title="Robotics Workshop")
    make_event(title="Chess Night", club_id=OTHER_CLUB_ID)
    make_event(title="Old Robotics Demo", start=-48)  # already ended
    assert client.get(EVENTS, params={"q": "robot"}, headers=STUDENT).json()["total"] == 1
    by_club = client.get(EVENTS, params={"club_id": OTHER_CLUB_ID}, headers=STUDENT).json()
    assert [e["title"] for e in by_club["items"]] == ["Chess Night"]
    history = client.get(EVENTS, params={"upcoming": False, "q": "robot"}, headers=STUDENT).json()
    assert history["total"] == 2
    window = {"start_time": at(FUTURE - 1).isoformat(), "end_time": at(FUTURE + 1).isoformat()}
    assert client.get(EVENTS, params=window, headers=STUDENT).json()["total"] == 2


def test_events_are_sorted_by_start_time(client, make_event):
    make_event(title="Later", start=FUTURE + 10)
    make_event(title="Sooner", start=FUTURE)
    titles = [e["title"] for e in client.get(EVENTS, headers=STUDENT).json()["items"]]
    assert titles == ["Sooner", "Later"]


# ------------------------------------------------------------------ publish


def test_publish_flow(client, make_event):
    draft = make_event(status=EventStatus.DRAFT)
    url = f"{EVENTS}/{draft.id}/publish"
    assert client.post(url, headers=STUDENT).status_code == 403
    published = client.post(url, headers=LEADER)
    assert published.status_code == 200
    assert published.json()["status"] == "published"
    assert published.json()["published_at"] is not None
    assert client.post(url, headers=LEADER).status_code == 409


def test_publishing_notifies_the_club_audience(client, make_event, club_gw):
    draft = make_event(status=EventStatus.DRAFT, title="Robotics Workshop")
    assert client.post(f"{EVENTS}/{draft.id}/publish", headers=LEADER).status_code == 200
    assert club_gw.notified == [(CLUB_ID, draft.id, "Robotics Workshop", LEADER_ID)]


def test_publish_succeeds_even_if_notifications_fail(client, make_event, club_gw):
    club_gw.notify_fails = True
    draft = make_event(status=EventStatus.DRAFT)
    response = client.post(f"{EVENTS}/{draft.id}/publish", headers=LEADER)
    assert response.status_code == 200
    assert response.json()["status"] == "published"
    assert club_gw.notified == []


def test_failed_publish_sends_no_notification(client, make_event, club_gw):
    draft = make_event(status=EventStatus.DRAFT)
    assert client.post(f"{EVENTS}/{draft.id}/publish", headers=STUDENT).status_code == 403
    assert club_gw.notified == []


def test_cannot_publish_event_that_already_started(client, make_event):
    draft = make_event(status=EventStatus.DRAFT, start=-1, hours=3)
    assert client.post(f"{EVENTS}/{draft.id}/publish", headers=LEADER).status_code == 400


# ------------------------------------------------------------------ update


def test_leader_edits_event_details(client, make_event, resource_gw):
    event = make_event()
    response = client.patch(
        f"{EVENTS}/{event.id}", headers=LEADER, json={"title": "New title", "capacity": 80}
    )
    assert response.status_code == 200
    assert response.json()["title"] == "New title"
    assert response.json()["capacity"] == 80
    assert not [c for c in resource_gw.calls if c[0] == "reschedule"]  # time unchanged


def test_time_change_reschedules_bookings(client, make_event, resource_gw):
    event = make_event()
    new_start, new_end = at(FUTURE + 24), at(FUTURE + 26)
    response = client.patch(
        f"{EVENTS}/{event.id}",
        headers=LEADER,
        json={"start_time": new_start.isoformat(), "end_time": new_end.isoformat()},
    )
    assert response.status_code == 200
    assert ("reschedule", event.id, new_start, new_end) in resource_gw.calls
    # the previous time is sent so every booking keeps its setup and clean-up time
    assert resource_gw.reschedule_previous == (event.start_time, event.end_time)


def test_reschedule_conflict_keeps_event_unchanged(client, make_event, resource_gw):
    event = make_event()
    original_start = event.start_time
    resource_gw.fail_with = ConflictError("Main Hall is already booked")
    response = client.patch(
        f"{EVENTS}/{event.id}",
        headers=LEADER,
        json={"start_time": at(FUTURE + 24).isoformat(), "end_time": at(FUTURE + 26).isoformat()},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Main Hall is already booked"
    current = client.get(f"{EVENTS}/{event.id}", headers=LEADER).json()
    assert datetime.fromisoformat(current["start_time"]) == original_start


def test_update_validation(client, make_event):
    event = make_event()
    url = f"{EVENTS}/{event.id}"
    before_start = {"end_time": at(FUTURE - 1).isoformat()}
    into_past = {"start_time": at(-3).isoformat(), "end_time": at(-2).isoformat()}
    assert client.patch(url, headers=LEADER, json=before_start).status_code == 400
    assert client.patch(url, headers=LEADER, json=into_past).status_code == 400
    assert client.patch(url, headers=OTHER_LEADER, json={"title": "Mine"}).status_code == 403


def test_cannot_edit_cancelled_or_finished_events(client, make_event):
    cancelled = make_event(status=EventStatus.CANCELLED)
    finished = make_event(start=-5, hours=2)
    body = {"title": "Too late"}
    assert client.patch(f"{EVENTS}/{cancelled.id}", headers=LEADER, json=body).status_code == 409
    assert client.patch(f"{EVENTS}/{finished.id}", headers=LEADER, json=body).status_code == 400


# ------------------------------------------------------------------ cancel


def test_cancel_cascades_to_resources(client, make_event, resource_gw):
    event = make_event()
    response = client.post(
        f"{EVENTS}/{event.id}/cancel", headers=LEADER, json={"reason": "Speaker unavailable"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["cancellation_reason"] == "Speaker unavailable"
    assert ("cancel_all", event.id) in resource_gw.calls


def test_admin_can_cancel_any_event(client, make_event):
    event = make_event(club_id=OTHER_CLUB_ID)
    assert client.post(f"{EVENTS}/{event.id}/cancel", headers=ADMIN, json={}).status_code == 200


def test_cancel_rules(client, make_event):
    event = make_event()
    finished = make_event(start=-5, hours=2)
    url = f"{EVENTS}/{event.id}/cancel"
    assert client.post(url, headers=STUDENT, json={}).status_code == 403
    assert client.post(url, headers=LEADER, json={}).status_code == 200
    assert client.post(url, headers=LEADER, json={}).status_code == 409
    finished_url = f"{EVENTS}/{finished.id}/cancel"
    assert client.post(finished_url, headers=LEADER, json={}).status_code == 400


def test_cancel_is_not_applied_when_resource_service_is_down(client, make_event, resource_gw):
    event = make_event()
    resource_gw.fail_with = ServiceUnavailableError("Resource service is unavailable")
    response = client.post(f"{EVENTS}/{event.id}/cancel", headers=LEADER, json={})
    assert response.status_code == 503
    assert client.get(f"{EVENTS}/{event.id}", headers=LEADER).json()["status"] == "published"


def test_cancelled_event_leaves_student_listing(client, make_event):
    event = make_event()
    client.post(f"{EVENTS}/{event.id}/cancel", headers=LEADER, json={})
    assert client.get(EVENTS, headers=STUDENT).json()["total"] == 0
