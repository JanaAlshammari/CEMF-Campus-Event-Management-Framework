"""Tests for volunteering events (volunteer hours) and the internal event lookup."""

import pytest

from services.event_service.models import EventStatus
from services.event_service.tests.conftest import LEADER, STUDENT, event_body

EVENTS = "/api/v1/events"
LOOKUP = "/api/v1/internal/events/lookup"
SERVICE_HEADERS = {"X-Service-Key": "test-internal-service-key"}


def test_create_and_change_volunteer_hours(client):
    created = client.post(EVENTS, headers=LEADER, json=event_body(volunteer_hours=2.5))
    assert created.status_code == 201
    event = created.json()
    assert event["volunteer_hours"] == 2.5

    url = f"{EVENTS}/{event['id']}"
    # editing other fields keeps the hours
    assert (
        client.patch(url, headers=LEADER, json={"title": "Beach clean-up"}).json()[
            "volunteer_hours"
        ]
        == 2.5
    )
    assert (
        client.patch(url, headers=LEADER, json={"volunteer_hours": 4}).json()["volunteer_hours"]
        == 4
    )
    # null makes it a regular event again
    assert (
        client.patch(url, headers=LEADER, json={"volunteer_hours": None}).json()["volunteer_hours"]
        is None
    )


def test_regular_events_have_no_volunteer_hours(client):
    assert client.post(EVENTS, headers=LEADER, json=event_body()).json()["volunteer_hours"] is None


@pytest.mark.parametrize("hours", [0, 0.25, 1.2, 24.5, -1])
def test_volunteer_hours_are_half_hours_up_to_a_day(client, hours):
    response = client.post(EVENTS, headers=LEADER, json=event_body(volunteer_hours=hours))
    assert response.status_code == 400


def test_filter_volunteering_events(client, make_event, session):
    regular = make_event(title="Talk")
    volunteer = make_event(title="Clean-up")
    volunteer.volunteer_hours = 3
    session.commit()

    def titles(query: str) -> list[str]:
        return [e["title"] for e in client.get(f"{EVENTS}{query}", headers=STUDENT).json()["items"]]

    assert titles("?volunteer=true") == [volunteer.title]
    assert titles("?volunteer=false") == [regular.title]
    assert sorted(titles("")) == sorted([regular.title, volunteer.title])


def test_internal_lookup_returns_events_of_any_status(client, make_event, session):
    draft = make_event(status=EventStatus.DRAFT, title="Draft")
    cancelled = make_event(status=EventStatus.CANCELLED, title="Cancelled")
    cancelled.volunteer_hours = 2
    session.commit()

    response = client.post(
        LOOKUP, headers=SERVICE_HEADERS, json={"event_ids": [draft.id, cancelled.id, 999]}
    )
    assert response.status_code == 200
    by_id = {e["id"]: e for e in response.json()}
    assert set(by_id) == {draft.id, cancelled.id}
    assert by_id[cancelled.id]["volunteer_hours"] == 2
    assert by_id[cancelled.id]["status"] == "cancelled"


def test_internal_lookup_requires_the_service_key(client):
    assert client.post(LOOKUP, json={"event_ids": [1]}).status_code in (401, 403)
    assert client.post(LOOKUP, headers=STUDENT, json={"event_ids": [1]}).status_code in (401, 403)
