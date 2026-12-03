"""Fixtures for Registration service tests (Event and Club services are faked)."""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from services.registration_service.database import db
from services.registration_service.main import app
from services.registration_service.services.gateways import get_club_gateway, get_event_gateway
from shared.clients import EventInfo, UserInfo
from shared.errors import NotFoundError
from shared.schemas import ClubAccessInfo
from shared.security import decode_access_token
from shared.testing import bearer, prepare_schema, truncate_all

CLUB_ID = 10
ADMIN_ID, LEADER_ID, OTHER_LEADER_ID = 1, 21, 40
STUDENT_ID, STUDENT2_ID = 30, 31
ADMIN, LEADER, OTHER_LEADER = bearer(ADMIN_ID, "admin"), bearer(LEADER_ID), bearer(OTHER_LEADER_ID)
STUDENT, STUDENT2 = bearer(STUDENT_ID), bearer(STUDENT2_ID)

PUBLISHED, FULL_SOON, DRAFT, CANCELLED, STARTED = 100, 101, 102, 103, 104
UNLIMITED = 105  # an online event without a seat limit


def at(hours: float) -> datetime:
    """A timezone-aware time `hours` from now."""
    return datetime.now(timezone.utc) + timedelta(hours=hours)


def _event(event_id: int, status: str = "published", capacity: int | None = 50, start: float = 48):
    return EventInfo(
        id=event_id,
        club_id=CLUB_ID,
        title=f"Event {event_id}",
        status=status,
        start_time=at(start),
        end_time=at(start + 2),
        capacity=capacity,
    )


class FakeEventGateway:
    """Behaves like GET /events/{id} on the Event service."""

    def __init__(self) -> None:
        self.events = {
            PUBLISHED: _event(PUBLISHED),
            FULL_SOON: _event(FULL_SOON, capacity=1),
            DRAFT: _event(DRAFT, status="draft"),
            CANCELLED: _event(CANCELLED, status="cancelled"),
            STARTED: _event(STARTED, start=-1),
            UNLIMITED: _event(UNLIMITED, capacity=None),
        }

    def get_event(self, event_id: int, token: str) -> EventInfo:
        event = self.events.get(event_id)
        organiser = int(decode_access_token(token)["sub"]) in (LEADER_ID, ADMIN_ID)
        if event is None or (event.status == "draft" and not organiser):
            raise NotFoundError("Event not found")
        return event


class FakeClubGateway:
    """Organiser checks and user lookups like the Club service."""

    organisers = {LEADER_ID}

    def get_access(self, club_id: int, token: str) -> ClubAccessInfo:
        claims = decode_access_token(token)
        user_id, is_admin = int(claims["sub"]), claims["role"] == "admin"
        manages = is_admin or (club_id == CLUB_ID and user_id in self.organisers)
        return ClubAccessInfo(
            club_id=club_id,
            club_name=f"Club {club_id}",
            user_id=user_id,
            global_role=claims["role"],
            club_is_active=True,
            membership_status="accepted" if manages else None,
            club_role="committee_leader" if manages and not is_admin else None,
            can_manage_events=manages,
            can_manage_club=False,
        )

    def lookup_users(self, user_ids: list[int]) -> dict[int, UserInfo]:
        return {
            uid: UserInfo(
                id=uid,
                email=f"user{uid}@example.edu",
                full_name=f"Student {uid}",
                university_id=f"22{uid:05d}",
                role="student",
                is_active=True,
            )
            for uid in user_ids
        }


@pytest.fixture(scope="session", autouse=True)
def registration_schema() -> Iterator[None]:
    """Create a fresh registration_svc schema for the session."""
    yield from prepare_schema(db)


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Empty every table after each test."""
    yield
    truncate_all(db)


@pytest.fixture
def event_gw() -> FakeEventGateway:
    """Fake Event service."""
    return FakeEventGateway()


@pytest.fixture
def client(event_gw: FakeEventGateway) -> Iterator[TestClient]:
    """HTTP client for the Registration service with fake gateways installed."""
    app.dependency_overrides[get_event_gateway] = lambda: event_gw
    app.dependency_overrides[get_club_gateway] = lambda: FakeClubGateway()
    yield TestClient(app)
    app.dependency_overrides.clear()


def register(client: TestClient, headers: dict, event_id: int = PUBLISHED):
    """POST /registrations helper."""
    return client.post("/api/v1/registrations", headers=headers, json={"event_id": event_id})
