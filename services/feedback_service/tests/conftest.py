"""Fixtures for Feedback service tests (Event, Club and Attendance services are faked)."""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from services.feedback_service.database import db
from services.feedback_service.main import app
from services.feedback_service.services.gateways import (
    get_attendance_gateway,
    get_club_gateway,
    get_event_gateway,
)
from shared.clients import EventInfo
from shared.errors import NotFoundError
from shared.schemas import ClubAccessInfo
from shared.security import decode_access_token
from shared.testing import bearer, prepare_schema, truncate_all

CLUB_ID = 10
ADMIN_ID, LEADER_ID, OTHER_LEADER_ID = 1, 21, 40
ATTENDEE_IDS = [30, 31, 32, 33]
ABSENT_ID = 50
ADMIN, LEADER, OTHER_LEADER = bearer(ADMIN_ID, "admin"), bearer(LEADER_ID), bearer(OTHER_LEADER_ID)
ATTENDEES = [bearer(uid) for uid in ATTENDEE_IDS]
ABSENT = bearer(ABSENT_ID)

ENDED, UPCOMING, CANCELLED, DRAFT = 1, 2, 3, 4


def _event(event_id: int, start_hours: float, status: str = "published") -> EventInfo:
    start = datetime.now(timezone.utc) + timedelta(hours=start_hours)
    return EventInfo(
        id=event_id,
        club_id=CLUB_ID,
        title=f"Event {event_id}",
        status=status,
        start_time=start,
        end_time=start + timedelta(hours=2),
        capacity=50,
    )


class FakeEventGateway:
    """GET /events/{id} on the Event service."""

    events = {
        ENDED: _event(ENDED, -5),
        UPCOMING: _event(UPCOMING, 48),
        CANCELLED: _event(CANCELLED, -5, status="cancelled"),
        DRAFT: _event(DRAFT, 48, status="draft"),
    }

    def get_event(self, event_id: int, token: str) -> EventInfo:
        event = self.events.get(event_id)
        organiser = int(decode_access_token(token)["sub"]) in (LEADER_ID, ADMIN_ID)
        if event is None or (event.status == "draft" and not organiser):
            raise NotFoundError("Event not found")
        return event


class FakeClubGateway:
    """Organiser checks like the Club service."""

    def get_access(self, club_id: int, token: str) -> ClubAccessInfo:
        claims = decode_access_token(token)
        user_id, is_admin = int(claims["sub"]), claims["role"] == "admin"
        manages = is_admin or user_id == LEADER_ID
        return ClubAccessInfo(
            club_id=club_id,
            club_name="Computer Science Club",
            user_id=user_id,
            global_role=claims["role"],
            club_is_active=True,
            membership_status=None,
            club_role="committee_leader" if manages and not is_admin else None,
            can_manage_events=manages,
            can_manage_club=False,
        )


class FakeAttendanceGateway:
    """Who attended which event."""

    def __init__(self) -> None:
        self.attended_by = {
            (event_id, uid) for event_id in (ENDED, UPCOMING, CANCELLED) for uid in ATTENDEE_IDS
        }

    def attended(self, event_id: int, user_id: int) -> bool:
        return (event_id, user_id) in self.attended_by

    def attendee_count(self, event_id: int, token: str) -> int:
        return sum(1 for e, _ in self.attended_by if e == event_id)


@pytest.fixture(scope="session", autouse=True)
def feedback_schema() -> Iterator[None]:
    """Create a fresh feedback_svc schema for the session."""
    yield from prepare_schema(db)


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Empty every table after each test."""
    yield
    truncate_all(db)


@pytest.fixture
def attendance_gw() -> FakeAttendanceGateway:
    """Fake Attendance service."""
    return FakeAttendanceGateway()


@pytest.fixture
def client(attendance_gw: FakeAttendanceGateway) -> Iterator[TestClient]:
    """HTTP client for the Feedback service with fake gateways installed."""
    app.dependency_overrides[get_event_gateway] = lambda: FakeEventGateway()
    app.dependency_overrides[get_club_gateway] = lambda: FakeClubGateway()
    app.dependency_overrides[get_attendance_gateway] = lambda: attendance_gw
    yield TestClient(app)
    app.dependency_overrides.clear()


def create_survey(client: TestClient, event_id: int = ENDED, questions: list | None = None):
    """Create a survey as the leader."""
    return client.post(
        "/api/v1/surveys",
        headers=LEADER,
        json={"event_id": event_id, "title": "Your feedback", "questions": questions or []},
    )


def submit(client: TestClient, headers: dict, rating: int = 5, event_id: int = ENDED, **extra):
    """Submit a response."""
    return client.post(
        f"/api/v1/events/{event_id}/survey/responses",
        headers=headers,
        json={"rating": rating, **extra},
    )
