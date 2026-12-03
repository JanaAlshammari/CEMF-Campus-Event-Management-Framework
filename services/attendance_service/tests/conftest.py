"""Fixtures for Attendance service tests (Event, Club and Registration services are faked)."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from services.attendance_service.database import db
from services.attendance_service.main import app
from services.attendance_service.schemas.attendance import Registrant, TicketCheck
from services.attendance_service.services.gateways import (
    get_club_gateway,
    get_event_gateway,
    get_registration_gateway,
)
from shared.clients import ClubEmblem, ClubInfo, EventInfo, UserInfo
from shared.errors import NotFoundError
from shared.schemas import ClubAccessInfo
from shared.security import decode_access_token
from shared.testing import bearer, prepare_schema, truncate_all

CLUB_ID = 10
ADMIN_ID, LEADER_ID, STUDENT_ID, STUDENT2_ID = 1, 21, 30, 31
ADMIN, LEADER = bearer(ADMIN_ID, "admin"), bearer(LEADER_ID)
NON_MEMBER_ID = 99
PRESIDENT_ID = 20  # president of CLUB_ID (manages the club, publishes its certificates)
PRESIDENT = bearer(PRESIDENT_ID)
MEMBER_IDS = {STUDENT_ID, 31, 32, 33}  # accepted members of CLUB_ID (besides the leader)
STUDENT, STUDENT2 = bearer(STUDENT_ID), bearer(STUDENT2_ID)

# events
RUNNING, LATE, FUTURE, DRAFT, CANCELLED, ENDED, OTHER = 1, 2, 3, 4, 5, 6, 7
VOLUNTEER, VOLUNTEER_CANCELLED = 8, 9  # volunteering events (3 h and 2 h)
OTHER_CLUB_ID = 11  # a club of another college
VOLUNTEER_OTHER_CLUB = 12  # its volunteering event (2 h)


def _png() -> bytes:
    """A small PNG, used as a club logo."""
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGBA", (8, 8), (64, 0, 128, 255)).save(buffer, format="PNG")
    return buffer.getvalue()


PNG = _png()


def now() -> datetime:
    """Current UTC time."""
    return datetime.now(timezone.utc)


def _event(
    event_id: int,
    start_min: float,
    length_min: float = 120,
    status: str = "published",
    volunteer_hours: float | None = None,
    club_id: int = CLUB_ID,
):
    start = now() + timedelta(minutes=start_min)
    return EventInfo(
        volunteer_hours=volunteer_hours,
        id=event_id,
        club_id=club_id,
        title=f"Event {event_id}",
        status=status,
        start_time=start,
        end_time=start + timedelta(minutes=length_min),
        capacity=100,
    )


class FakeEventGateway:
    """GET /events/{id} on the Event service."""

    def __init__(self) -> None:
        self.events = {
            RUNNING: _event(RUNNING, -10),  # started 10 min ago: check-ins earn certificates
            LATE: _event(LATE, -60),  # started an hour ago: past the 30-min threshold
            FUTURE: _event(FUTURE, 5 * 24 * 60),  # in 5 days: too early to open check-in
            DRAFT: _event(DRAFT, 30, status="draft"),
            CANCELLED: _event(CANCELLED, -10, status="cancelled"),
            ENDED: _event(ENDED, -300),
            OTHER: _event(OTHER, -10),
            VOLUNTEER: _event(VOLUNTEER, -2000, volunteer_hours=3),
            VOLUNTEER_CANCELLED: _event(
                VOLUNTEER_CANCELLED, -3000, status="cancelled", volunteer_hours=2
            ),
            VOLUNTEER_OTHER_CLUB: _event(
                VOLUNTEER_OTHER_CLUB, -2500, volunteer_hours=2, club_id=OTHER_CLUB_ID
            ),
        }

    def get_event(self, event_id: int, token: str) -> EventInfo:
        if event_id not in self.events:
            raise NotFoundError("Event not found")
        return self.events[event_id]

    def lookup_events(self, event_ids: list[int]) -> dict[int, EventInfo]:
        return {i: self.events[i] for i in event_ids if i in self.events}


class FakeClubGateway:
    """Organiser checks and names like the Club service."""

    def get_access(self, club_id: int, token: str) -> ClubAccessInfo:
        claims = decode_access_token(token)
        user_id, is_admin = int(claims["sub"]), claims["role"] == "admin"
        president = user_id == PRESIDENT_ID and club_id == CLUB_ID
        manages = is_admin or user_id == LEADER_ID or president
        return ClubAccessInfo(
            club_id=club_id,
            club_name="Computer Science Club",
            user_id=user_id,
            global_role=claims["role"],
            club_is_active=True,
            membership_status=None,
            club_role=(
                "president"
                if president
                else "committee_leader" if manages and not is_admin else None
            ),
            can_manage_events=manages,
            can_manage_club=is_admin or president,
        )

    def list_committees(self, club_id: int, token: str) -> list[dict]:
        claims = decode_access_token(token)
        user_id, is_admin = int(claims["sub"]), claims["role"] == "admin"
        manages = is_admin or (user_id == PRESIDENT_ID and club_id == CLUB_ID)
        return [  # the leader leads Media, not Events
            {"id": 1, "name": "Media", "can_manage_members": manages or user_id == LEADER_ID},
            {"id": 2, "name": "Events", "can_manage_members": manages},
        ]

    def get_member_access(self, club_id: int, user_id: int) -> ClubAccessInfo:
        member = user_id in MEMBER_IDS or user_id == LEADER_ID
        return ClubAccessInfo(
            club_id=club_id,
            club_name="Computer Science Club",
            user_id=user_id,
            global_role="admin" if user_id == ADMIN_ID else "student",
            club_is_active=True,
            membership_status="accepted" if member else None,
            club_role=(
                ("committee_leader" if user_id == LEADER_ID else "member") if member else None
            ),
            can_manage_events=user_id in (LEADER_ID, ADMIN_ID),
            can_manage_club=False,
        )

    def lookup_clubs(self, club_ids: list[int]) -> dict[int, ClubInfo]:
        return {cid: CLUBS[cid] for cid in club_ids if cid in CLUBS}

    def lookup_users(self, user_ids: list[int]) -> dict[int, UserInfo]:
        return {
            uid: UserInfo(
                id=uid,
                email=f"u{uid}@example.edu",
                full_name=f"Student {uid}",
                university_id=f"22{uid:05d}",
                national_id=f"10000000{uid:02d}",
                role="student",
                is_active=True,
            )
            for uid in user_ids
        }


@dataclass
class FakeTicket:
    """A ticket as the Registration service knows it."""

    event_id: int
    registration_id: int
    user_id: int
    cancelled: bool = False
    checked_in_at: datetime | None = None


class FakeRegistrationGateway:
    """Simulates POST /internal/tickets/check-in and the seat count."""

    def __init__(self) -> None:
        self.tickets = {
            "AAAA-AAAA-AAAA": FakeTicket(RUNNING, 101, STUDENT_ID),
            "BBBB-BBBB-BBBB": FakeTicket(RUNNING, 102, STUDENT2_ID),
            "CCCC-CCCC-CCCC": FakeTicket(RUNNING, 103, 32, cancelled=True),
            "DDDD-DDDD-DDDD": FakeTicket(OTHER, 104, 33),
            "EEEE-EEEE-EEEE": FakeTicket(LATE, 105, STUDENT_ID),
        }

    def check_in(self, ticket_code: str, event_id: int) -> TicketCheck:
        code = ticket_code.strip().upper()
        ticket = self.tickets.get(code)
        if ticket is None:
            return TicketCheck(result="not_found", message="Ticket not found.", ticket_code=code)
        if ticket.event_id != event_id:
            return TicketCheck(
                result="wrong_event",
                message="This ticket is for a different event.",
                ticket_code=code,
            )
        info = {
            "ticket_code": code,
            "registration_id": ticket.registration_id,
            "user_id": ticket.user_id,
        }
        if ticket.cancelled:
            return TicketCheck(
                result="cancelled", message="This ticket is no longer valid.", **info
            )
        if ticket.checked_in_at is not None:
            return TicketCheck(
                result="already_checked_in",
                message="Already used.",
                checked_in_at=ticket.checked_in_at,
                **info,
            )
        ticket.checked_in_at = now()
        return TicketCheck(
            result="accepted", message="Checked in.", checked_in_at=ticket.checked_in_at, **info
        )

    def registrants(self, event_id: int) -> list[Registrant]:
        return [
            Registrant(
                registration_id=t.registration_id,
                user_id=t.user_id,
                ticket_code=code,
                checked_in_at=t.checked_in_at,
            )
            for code, t in self.tickets.items()
            if t.event_id == event_id and not t.cancelled
        ]

    def registered_count(self, event_id: int, token: str) -> int:
        return sum(1 for t in self.tickets.values() if t.event_id == event_id and not t.cancelled)


CLUBS = {
    CLUB_ID: ClubInfo(
        id=CLUB_ID,
        name="Computer Science Club",
        college_id=1,
        college_name="College of Computing",
        college_name_ar="كلية الحوسبة",
        has_logo=True,
    ),
    OTHER_CLUB_ID: ClubInfo(
        id=OTHER_CLUB_ID,
        name="Robotics Club",
        college_id=2,
        college_name="College of Engineering",
        college_name_ar="كلية الهندسة",
    ),
}


@pytest.fixture(autouse=True)
def fake_emblems(monkeypatch) -> list[int]:
    """Club names, colleges and logos for certificates, without the Club service.
    Returns the ids asked for."""
    import base64

    from services.attendance_service.services import certificates, term_certificates

    asked: list[int] = []

    def fetch(club_id: int):
        asked.append(club_id)
        info = CLUBS.get(club_id)
        if info is None:
            return None
        logo = base64.b64encode(PNG).decode() if info.has_logo else None
        return ClubEmblem(**info.model_dump(), logo_base64=logo, logo_content_type="image/png")

    monkeypatch.setattr(certificates, "fetch_emblem", fetch)
    monkeypatch.setattr(term_certificates, "fetch_emblem", fetch)
    return asked


class NoticeRecorder:
    """Stands in for the Club service when certificates are published (background tasks
    call the gateway directly): records the notices instead of sending them."""

    def __init__(self) -> None:
        self.items: list[dict] = []

    def notify_certificates(self, items: list[dict]) -> int:
        self.items.extend(items)
        return len(items)


@pytest.fixture(autouse=True)
def notices(monkeypatch) -> NoticeRecorder:
    """Published-certificate notifications, captured (never sent to a real service)."""
    from services.attendance_service.services import issuance, term_certificates

    recorder = NoticeRecorder()
    monkeypatch.setattr(issuance, "get_club_gateway", lambda: recorder)
    monkeypatch.setattr(term_certificates, "get_club_gateway", lambda: recorder)
    return recorder


@pytest.fixture(scope="session", autouse=True)
def attendance_schema() -> Iterator[None]:
    """Create a fresh attendance_svc schema for the session."""
    yield from prepare_schema(db)


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Empty every table after each test."""
    yield
    truncate_all(db)


@pytest.fixture
def registration_gw() -> FakeRegistrationGateway:
    """Fake Registration service."""
    return FakeRegistrationGateway()


@pytest.fixture
def client(registration_gw: FakeRegistrationGateway) -> Iterator[TestClient]:
    """HTTP client for the Attendance service with fake gateways installed."""
    app.dependency_overrides[get_event_gateway] = lambda: FakeEventGateway()
    app.dependency_overrides[get_club_gateway] = lambda: FakeClubGateway()
    app.dependency_overrides[get_registration_gateway] = lambda: registration_gw
    yield TestClient(app)
    app.dependency_overrides.clear()


def publish_all() -> None:
    """Release every stored certificate to its student (what the organisers' Publish
    action does after an event; these tests' events are still running)."""
    from services.attendance_service.models import Certificate, TermCertificate

    with db.session() as session:
        session.query(Certificate).update({"is_published": True})
        session.query(TermCertificate).update({"is_published": True})
        session.commit()


def open_check_in(client: TestClient, event_id: int = RUNNING):
    """Open check-in as the leader."""
    return client.post(f"/api/v1/events/{event_id}/check-in/open", headers=LEADER)


def scan(client: TestClient, code: str, event_id: int = RUNNING, method: str = "qr"):
    """Check a ticket in as the leader."""
    return client.post(
        f"/api/v1/events/{event_id}/check-ins",
        headers=LEADER,
        json={"ticket_code": code, "method": method},
    )
