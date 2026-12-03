"""Fixtures for Event service tests.

The Club and Resource services are replaced with in-memory fakes through
FastAPI dependency overrides, so these tests don't need other services running.
"""

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from services.event_service.database import db
from services.event_service.main import app
from services.event_service.models import Event, EventStatus
from services.event_service.schemas.events import BookingInfo
from services.event_service.services.gateways import (
    get_club_gateway,
    get_registration_gateway,
    get_resource_gateway,
)
from shared.auth import ORGANISER_ROLES, PRESIDENT_ROLES, ClubRole
from shared.database import utcnow
from shared.errors import AppError, ConflictError, NotFoundError, ServiceUnavailableError
from shared.schemas import ClubAccessInfo
from shared.security import decode_access_token
from shared.testing import bearer, prepare_schema, truncate_all

CLUB_ID = 10
OTHER_CLUB_ID = 11
INACTIVE_CLUB_ID = 12
ADMIN_ID, PRESIDENT_ID, LEADER_ID, STUDENT_ID, OTHER_LEADER_ID = 1, 20, 21, 30, 40

ADMIN = bearer(ADMIN_ID, "admin")
PRESIDENT = bearer(PRESIDENT_ID)
LEADER = bearer(LEADER_ID)
STUDENT = bearer(STUDENT_ID)
OTHER_LEADER = bearer(OTHER_LEADER_ID)


class FakeClubGateway:
    """Answers club-access questions like the Club service would."""

    def __init__(self) -> None:
        self.clubs = {CLUB_ID: True, OTHER_CLUB_ID: True, INACTIVE_CLUB_ID: False}
        self.roles = {
            (PRESIDENT_ID, CLUB_ID): ClubRole.PRESIDENT,
            (LEADER_ID, CLUB_ID): ClubRole.COMMITTEE_LEADER,
            (LEADER_ID, INACTIVE_CLUB_ID): ClubRole.COMMITTEE_LEADER,
            (STUDENT_ID, CLUB_ID): ClubRole.MEMBER,
            (OTHER_LEADER_ID, OTHER_CLUB_ID): ClubRole.COMMITTEE_LEADER,
        }
        self.notified: list[tuple] = []  # (club_id, event_id, title, publisher id)
        self.notify_fails = False

    def notify_event_published(
        self, club_id, event_id, title, start_time, location, published_by_user_id
    ) -> int:
        if self.notify_fails:
            raise ServiceUnavailableError("Club service is down")
        self.notified.append((club_id, event_id, title, published_by_user_id))
        return 3

    def get_access(self, club_id: int, token: str) -> ClubAccessInfo:
        claims = decode_access_token(token)
        user_id, is_admin = int(claims["sub"]), claims["role"] == "admin"
        if club_id not in self.clubs:
            raise NotFoundError("Club not found")
        role = self.roles.get((user_id, club_id))
        return ClubAccessInfo(
            club_id=club_id,
            club_name=f"Club {club_id}",
            user_id=user_id,
            global_role=claims["role"],
            club_is_active=self.clubs[club_id],
            membership_status="accepted" if role else None,
            club_role=role,
            can_manage_events=is_admin or role in ORGANISER_ROLES,
            can_manage_club=is_admin or role in PRESIDENT_ROLES,
        )


class FakeResourceGateway:
    """Records calls and simulates the Resource service's booking endpoints."""

    def __init__(self) -> None:
        self.bookings: dict[int, BookingInfo] = {}
        self.calls: list[tuple] = []
        self.fail_with: AppError | None = None

    def _maybe_fail(self) -> None:
        if self.fail_with is not None:
            raise self.fail_with

    def book(
        self,
        event,
        resource_id,
        user_id,
        notes,
        *,
        quantity=1,
        start=None,
        end=None,
        auto_approve=False,
    ) -> BookingInfo:
        start, end = start or event.start_time, end or event.end_time
        self.calls.append(("book", event.id, resource_id, start, end))
        self.last_book = {"quantity": quantity, "auto_approve": auto_approve, "user_id": user_id}
        self._maybe_fail()
        booking = BookingInfo(
            id=len(self.bookings) + 1,
            resource_id=resource_id,
            resource_name=f"Resource {resource_id}",
            event_id=event.id,
            club_id=event.club_id,
            start_time=start,
            end_time=end,
            quantity=quantity,
            status="confirmed" if auto_approve else "pending",
            notes=notes,
            created_at=utcnow(),
            cancelled_at=None,
        )
        self.bookings[booking.id] = booking
        return booking

    def list_for_event(self, event_id: int) -> list[BookingInfo]:
        return [b for b in self.bookings.values() if b.event_id == event_id]

    def list_for_club(self, club_id: int) -> list[BookingInfo]:
        return [b for b in self.bookings.values() if b.club_id == club_id]

    def cancel(self, event_id: int, booking_id: int) -> BookingInfo:
        self.calls.append(("cancel", event_id, booking_id))
        booking = self.bookings.get(booking_id)
        if booking is None or booking.event_id != event_id:
            raise NotFoundError("Booking not found for this event")
        booking.status = "cancelled"
        return booking

    def cancel_all(self, event_id: int) -> int:
        self.calls.append(("cancel_all", event_id))
        self._maybe_fail()
        return 0

    def reschedule(
        self,
        event_id: int,
        start: datetime,
        end: datetime,
        previous_start: datetime | None = None,
        previous_end: datetime | None = None,
    ) -> None:
        self.calls.append(("reschedule", event_id, start, end))
        self.reschedule_previous = (previous_start, previous_end)
        self._maybe_fail()


class FakeRegistrationGateway:
    """Simulates the Registration service: a fixed number of registered students."""

    def __init__(self, log: list[tuple]) -> None:
        self.calls = log  # shared with the resource fake to check call order
        self.registered = 0
        self.fail_with: AppError | None = None
        self.registered_users: set[tuple[int, int]] = set()  # (event_id, user_id)

    def is_registered(self, event_id: int, user_id: int) -> bool:
        return (event_id, user_id) in self.registered_users

    def cancel_all(self, event_id: int) -> int:
        self.calls.append(("registrations_cancel_all", event_id))
        if self.fail_with is not None:
            raise self.fail_with
        return self.registered

    def set_capacity(self, event_id: int, capacity: int | None) -> None:
        self.calls.append(("set_capacity", event_id, capacity))
        if capacity is not None and self.registered > capacity:
            raise ConflictError(f"{self.registered} students are already registered")


@pytest.fixture(scope="session", autouse=True)
def event_schema() -> Iterator[None]:
    """Create a fresh event_svc schema for the session."""
    yield from prepare_schema(db)


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Empty every table after each test."""
    yield
    truncate_all(db)


@pytest.fixture
def club_gw() -> FakeClubGateway:
    """Fake Club service."""
    return FakeClubGateway()


@pytest.fixture
def resource_gw() -> FakeResourceGateway:
    """Fake Resource service."""
    return FakeResourceGateway()


@pytest.fixture
def registration_gw(resource_gw: FakeResourceGateway) -> FakeRegistrationGateway:
    """Fake Registration service (logs into the same call list as the resource fake)."""
    return FakeRegistrationGateway(resource_gw.calls)


@pytest.fixture
def client(
    club_gw: FakeClubGateway,
    resource_gw: FakeResourceGateway,
    registration_gw: FakeRegistrationGateway,
) -> Iterator[TestClient]:
    """HTTP client for the Event service with fake gateways installed."""
    app.dependency_overrides[get_club_gateway] = lambda: club_gw
    app.dependency_overrides[get_resource_gateway] = lambda: resource_gw
    app.dependency_overrides[get_registration_gateway] = lambda: registration_gw
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def session() -> Iterator[Session]:
    """A database session for arranging test data directly."""
    s = db.session()
    yield s
    s.close()


def at(hours: float) -> datetime:
    """A timezone-aware time `hours` from a point one week ahead (negative = past)."""
    base = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    return base + timedelta(hours=hours)


FUTURE = 7 * 24  # one week ahead, in hours


@pytest.fixture
def make_event(session: Session) -> Callable[..., Event]:
    """Factory that inserts an event directly (bypassing API rules, e.g. for past events)."""

    def _make(
        status: EventStatus = EventStatus.PUBLISHED,
        club_id: int = CLUB_ID,
        start: float = FUTURE,
        hours: float = 2,
        title: str = "Intro to AI",
    ) -> Event:
        event = Event(
            club_id=club_id,
            title=title,
            description="Learn the basics",
            location="Hall A",
            start_time=at(start),
            end_time=at(start + hours),
            capacity=50,
            status=status,
            created_by_user_id=LEADER_ID,
        )
        session.add(event)
        session.commit()
        return event

    return _make


def event_body(**overrides) -> dict:
    """Valid JSON body for POST /events."""
    body = {
        "club_id": CLUB_ID,
        "title": "Hackathon",
        "description": "24h coding",
        "location": "Lab 3",
        "start_time": at(FUTURE).isoformat(),
        "end_time": at(FUTURE + 3).isoformat(),
        "capacity": 40,
    }
    body.update(overrides)
    return body
