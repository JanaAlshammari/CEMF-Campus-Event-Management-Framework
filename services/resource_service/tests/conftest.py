"""Fixtures for Resource service tests (uses the cemf_test database)."""

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from services.resource_service.database import db
from services.resource_service.main import app
from services.resource_service.models import Resource, ResourceType
from shared.clients import get_club_gateway
from shared.testing import prepare_schema, truncate_all

ADMIN_ID = 1
STUDENT_ID = 2


@pytest.fixture(scope="session", autouse=True)
def resource_schema() -> Iterator[None]:
    """Create a fresh resource_svc schema (with btree_gist) for the session."""
    yield from prepare_schema(db)


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Empty every table after each test."""
    yield
    truncate_all(db)


class FakeClubGateway:
    """Records the booking-decision notifications sent to the Club service."""

    def __init__(self) -> None:
        self.decisions: list[dict] = []
        self.fails = False

    def notify_booking_decision(self, club_id: int, **kwargs) -> int:
        if self.fails:
            from shared.errors import ServiceUnavailableError

            raise ServiceUnavailableError("Club service is down")
        self.decisions.append({"club_id": club_id, **kwargs})
        return 2


@pytest.fixture
def club_gw() -> FakeClubGateway:
    """The fake Club gateway used by the app during a test."""
    return FakeClubGateway()


@pytest.fixture
def client(club_gw: FakeClubGateway) -> Iterator[TestClient]:
    """HTTP client for the Resource service app."""
    app.dependency_overrides[get_club_gateway] = lambda: club_gw
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def session() -> Iterator[Session]:
    """A database session for arranging test data directly."""
    s = db.session()
    yield s
    s.close()


@pytest.fixture
def make_resource(session: Session) -> Callable[..., Resource]:
    """Factory that inserts a resource directly into the database."""
    counter = {"n": 0}

    def _make(
        name: str | None = None,
        resource_type: ResourceType = ResourceType.ROOM,
        capacity: int | None = 50,
        is_active: bool = True,
        quantity: int = 1,
    ) -> Resource:
        counter["n"] += 1
        resource = Resource(
            name=name or f"Room {counter['n']}",
            resource_type=resource_type,
            description="",
            location="Building A",
            capacity=capacity,
            is_active=is_active,
            quantity=quantity,
        )
        session.add(resource)
        session.commit()
        return resource

    return _make


def at(hours: float) -> datetime:
    """A timezone-aware time `hours` from now, rounded to the minute."""
    base = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=7)
    return base + timedelta(hours=hours)


def booking_body(
    resource_id: int,
    start: float,
    end: float,
    event_id: int = 100,
    *,
    quantity: int = 1,
    auto_approve: bool = True,
) -> dict:
    """JSON body for POST /internal/bookings (approved at once unless `auto_approve=False`)."""
    return {
        "resource_id": resource_id,
        "event_id": event_id,
        "club_id": 10,
        "booked_by_user_id": 5,
        "start_time": at(start).isoformat(),
        "end_time": at(end).isoformat(),
        "quantity": quantity,
        "auto_approve": auto_approve,
    }
