"""Tests for deleting a draft event: only its creator, while President / Vice President."""

import pytest

from services.event_service.models import Event
from services.event_service.tests.conftest import (
    ADMIN,
    CLUB_ID,
    LEADER,
    PRESIDENT,
    STUDENT,
    event_body,
)
from shared.auth import ClubRole
from shared.errors import ServiceUnavailableError
from shared.testing import bearer

EVENTS = "/api/v1/events"
VICE_ID, OTHER_PRESIDENT_ID = 22, 23
VICE = bearer(VICE_ID)
OTHER_PRESIDENT = bearer(OTHER_PRESIDENT_ID)


@pytest.fixture(autouse=True)
def more_officers(club_gw):
    club_gw.roles[(VICE_ID, CLUB_ID)] = ClubRole.VICE_PRESIDENT
    club_gw.roles[(OTHER_PRESIDENT_ID, CLUB_ID)] = ClubRole.PRESIDENT


def _draft(client, headers) -> int:
    response = client.post(EVENTS, headers=headers, json=event_body())
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.parametrize("creator", [PRESIDENT, VICE])
def test_creator_president_or_vice_deletes_own_draft(client, session, resource_gw, creator):
    event_id = _draft(client, creator)
    response = client.delete(f"{EVENTS}/{event_id}", headers=creator)
    assert response.status_code == 204
    assert session.get(Event, event_id) is None
    assert ("cancel_all", event_id) in resource_gw.calls  # its venue requests are released
    assert client.get(f"{EVENTS}/{event_id}", headers=creator).status_code == 404


@pytest.mark.parametrize("other", [OTHER_PRESIDENT, VICE, LEADER, ADMIN])
def test_only_the_creator_can_delete_a_draft(client, session, other):
    event_id = _draft(client, PRESIDENT)
    response = client.delete(f"{EVENTS}/{event_id}", headers=other)
    assert response.status_code == 403
    assert response.json()["reason"] == "not_draft_creator"
    assert session.get(Event, event_id) is not None


def test_committee_leader_cannot_delete_even_own_draft(client):
    event_id = _draft(client, LEADER)
    response = client.delete(f"{EVENTS}/{event_id}", headers=LEADER)
    assert response.status_code == 403


def test_creator_who_lost_the_role_cannot_delete(client, club_gw):
    event_id = _draft(client, VICE)
    club_gw.roles[(VICE_ID, CLUB_ID)] = ClubRole.MEMBER
    assert client.delete(f"{EVENTS}/{event_id}", headers=VICE).status_code == 404


def test_draft_stays_hidden_from_students(client):
    event_id = _draft(client, PRESIDENT)
    assert client.delete(f"{EVENTS}/{event_id}", headers=STUDENT).status_code == 404


def test_published_event_cannot_be_deleted(client, session):
    event_id = _draft(client, PRESIDENT)
    client.post(f"{EVENTS}/{event_id}/publish", headers=PRESIDENT)
    response = client.delete(f"{EVENTS}/{event_id}", headers=PRESIDENT)
    assert response.status_code == 409
    assert response.json()["reason"] == "not_draft"
    assert session.get(Event, event_id) is not None


def test_draft_is_kept_if_its_bookings_cannot_be_released(client, session, resource_gw):
    event_id = _draft(client, PRESIDENT)
    resource_gw.fail_with = ServiceUnavailableError("Resource service is down")
    assert client.delete(f"{EVENTS}/{event_id}", headers=PRESIDENT).status_code == 503
    assert session.get(Event, event_id) is not None


def test_unknown_event_is_404(client):
    assert client.delete(f"{EVENTS}/999999", headers=PRESIDENT).status_code == 404
