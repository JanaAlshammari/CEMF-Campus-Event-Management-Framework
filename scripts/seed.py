"""Create demo accounts, clubs, resources, events and a booking. Safe to re-run.

Usage (after `python -m scripts.init_db`):
    python -m scripts.seed

All demo accounts use the password in SEED_DEFAULT_PASSWORD (.env).
Existing records are left as they are (nothing is duplicated or overwritten).
"""

import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.club_service.database import db as club_db
from services.club_service.models import (
    Club,
    ClubRole,
    GlobalRole,
    Membership,
    MembershipStatus,
    User,
)
from shared.config import PLACEHOLDER_PREFIX, get_settings
from shared.database import utcnow
from shared.security import hash_password


@dataclass(frozen=True)
class DemoUser:
    """A demo account definition."""

    key: str
    email: str
    full_name: str
    role: GlobalRole
    university_id: str | None = None


DEMO_USERS: list[DemoUser] = [
    DemoUser("admin", "admin@example.edu", "System Administrator", GlobalRole.ADMIN),
    DemoUser("president", "president@example.edu", "Sara Alqahtani", GlobalRole.STUDENT, "2210001"),
    DemoUser("leader", "leader@example.edu", "Omar Alharbi", GlobalRole.STUDENT, "2210002"),
    DemoUser("student", "student@example.edu", "Noura Alshammari", GlobalRole.STUDENT, "2210003"),
    DemoUser("member", "member@example.edu", "Fahad Aldossary", GlobalRole.STUDENT, "2210004"),
]

DEMO_CLUBS: list[dict[str, str]] = [
    {
        "name": "Computer Science Club",
        "description": "A community for students who love programming, AI and building software.",
        "activities": "Hackathons, coding workshops, tech talks, competitive programming practice.",
    },
    {
        "name": "Photography Club",
        "description": "Learn photography and share your work with fellow students.",
        "activities": "Photo walks, editing workshops, campus exhibitions.",
    },
    {
        "name": "Debate Club",
        "description": "Sharpen your public speaking and critical thinking skills.",
        "activities": "Weekly debates, inter-university tournaments, speaking workshops.",
    },
]

# (user key, club name, status, club role)
DEMO_MEMBERSHIPS: list[tuple[str, str, MembershipStatus, ClubRole]] = [
    ("president", "Computer Science Club", MembershipStatus.ACCEPTED, ClubRole.PRESIDENT),
    ("leader", "Computer Science Club", MembershipStatus.ACCEPTED, ClubRole.COMMITTEE_LEADER),
    ("member", "Computer Science Club", MembershipStatus.ACCEPTED, ClubRole.MEMBER),
    ("student", "Computer Science Club", MembershipStatus.PENDING, ClubRole.MEMBER),
]


def get_or_create_user(db: Session, spec: DemoUser, password_hash: str) -> tuple[User, bool]:
    """Return the existing user with this email, or create it."""
    user = db.scalar(select(User).where(User.email == spec.email))
    if user is not None:
        return user, False
    user = User(
        email=spec.email,
        full_name=spec.full_name,
        university_id=spec.university_id,
        password_hash=password_hash,
        role=spec.role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user, True


def get_or_create_club(db: Session, data: dict[str, str]) -> tuple[Club, bool]:
    """Return the existing club with this name, or create it."""
    club = db.scalar(select(Club).where(func.lower(Club.name) == data["name"].lower()))
    if club is not None:
        return club, False
    club = Club(**data, is_active=True)
    db.add(club)
    db.flush()
    return club, True


def ensure_membership(
    db: Session, user: User, club: Club, status: MembershipStatus, role: ClubRole
) -> bool:
    """Create the membership unless the user already has one (any status) in this club."""
    exists = db.scalar(
        select(Membership.id).where(Membership.user_id == user.id, Membership.club_id == club.id)
    )
    if exists is not None:
        return False
    db.add(
        Membership(
            user_id=user.id,
            club_id=club.id,
            status=status,
            club_role=role,
            motivation="I would like to join and contribute to the club's activities.",
            decided_at=utcnow() if status == MembershipStatus.ACCEPTED else None,
        )
    )
    db.flush()
    return True


def main() -> int:
    """Entry point."""
    settings = get_settings()
    password = settings.seed_default_password
    if password.startswith(PLACEHOLDER_PREFIX):
        print("Note: SEED_DEFAULT_PASSWORD is still the placeholder from .env.example.")

    password_hash = hash_password(password)
    with club_db.session() as db:
        users: dict[str, User] = {}
        for spec in DEMO_USERS:
            users[spec.key], created = get_or_create_user(db, spec, password_hash)
            print(f"[{'new' if created else 'ok '}] user  {spec.email:<24} ({spec.role.value})")

        clubs: dict[str, Club] = {}
        for data in DEMO_CLUBS:
            clubs[data["name"]], created = get_or_create_club(db, data)
            print(f"[{'new' if created else 'ok '}] club  {data['name']}")

        for user_key, club_name, status, role in DEMO_MEMBERSHIPS:
            created = ensure_membership(db, users[user_key], clubs[club_name], status, role)
            label = f"{users[user_key].email} -> {club_name} ({status.value}, {role.value})"
            print(f"[{'new' if created else 'ok '}] membership  {label}")

        db.commit()
        cs_club_id = clubs["Computer Science Club"].id
        organiser_id = users["leader"].id
        attendee_ids = {users[k].email: users[k].id for k in ("student", "member")}

    resources = seed_resources()
    events = seed_events(cs_club_id, organiser_id)
    seed_bookings(events, resources, cs_club_id, organiser_id)
    seed_registrations(events["Intro to Python Workshop"], cs_club_id, attendee_ids)
    seed_past_event(cs_club_id, organiser_id, attendee_ids)

    print("\nSeed complete. Log in with any demo email and the SEED_DEFAULT_PASSWORD value.")
    return 0


# --------------------------------------------------------------------------
# Each section below writes only through that service's own models (its own
# schema). Ids from other services (club_id, event_id, user ids) are stored as
# logical references, exactly as the services do at runtime.
# --------------------------------------------------------------------------

DEMO_RESOURCES: list[dict] = [
    {"name": "Main Auditorium", "resource_type": "hall", "location": "Building 1", "capacity": 400},
    {"name": "Seminar Room 101", "resource_type": "room", "location": "Building 2", "capacity": 40},
    {"name": "Computer Lab 3", "resource_type": "lab", "location": "Building 2", "capacity": 30},
    {"name": "Portable Projector", "resource_type": "equipment", "location": "IT Store"},
    {"name": "Sound System", "resource_type": "equipment", "location": "IT Store"},
]


def seed_resources() -> dict[str, int]:
    """Create demo resources (Resource service schema). Returns name -> id."""
    from services.resource_service.database import db as resource_db
    from services.resource_service.models import Resource

    ids: dict[str, int] = {}
    with resource_db.session() as db:
        for data in DEMO_RESOURCES:
            resource = db.scalar(
                select(Resource).where(func.lower(Resource.name) == data["name"].lower())
            )
            created = resource is None
            if created:
                resource = Resource(description="", is_active=True, **data)
                db.add(resource)
                db.flush()
            ids[data["name"]] = resource.id
            print(f"[{'new' if created else 'ok '}] resource  {data['name']}")
        db.commit()
    return ids


def _days_ahead(days: int, hour_utc: int) -> datetime:
    """A whole-hour UTC time `days` from today."""
    base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return (base + timedelta(days=days)).replace(hour=hour_utc)


def seed_events(club_id: int, organiser_id: int) -> dict[str, int]:
    """Create one published and one draft event (Event service schema). Returns title -> id."""
    from services.event_service.database import db as event_db
    from services.event_service.models import Event, EventStatus

    demo = [
        (
            "Intro to Python Workshop",
            EventStatus.PUBLISHED,
            10,
            "Seminar Room 101",
            35,
            "Hands-on introduction to Python for beginners. Bring your laptop!",
        ),
        (
            "Hackathon Planning Meeting",
            EventStatus.DRAFT,
            14,
            "Computer Lab 3",
            25,
            "Organising committee meeting for the spring hackathon.",
        ),
    ]
    ids: dict[str, int] = {}
    with event_db.session() as db:
        for title, status, days, location, capacity, description in demo:
            event = db.scalar(select(Event).where(Event.club_id == club_id, Event.title == title))
            created = event is None
            if created:
                start = _days_ahead(days, 13)  # 13:00 UTC = 16:00 in Saudi Arabia
                event = Event(
                    club_id=club_id,
                    title=title,
                    description=description,
                    location=location,
                    start_time=start,
                    end_time=start + timedelta(hours=2),
                    capacity=capacity,
                    status=status,
                    created_by_user_id=organiser_id,
                    published_at=utcnow() if status == EventStatus.PUBLISHED else None,
                )
                db.add(event)
                db.flush()
            ids[title] = event.id
            print(f"[{'new' if created else 'ok '}] event  {title} ({status.value})")
        db.commit()
    return ids


def seed_bookings(
    events: dict[str, int], resources: dict[str, int], club_id: int, organiser_id: int
) -> None:
    """Book the seminar room for the published workshop (atomic booking rules apply)."""
    from services.event_service.database import db as event_db
    from services.event_service.models import Event
    from services.resource_service.database import db as resource_db
    from services.resource_service.models import BookingStatus, ResourceBooking
    from services.resource_service.schemas.resources import BookingCreate
    from services.resource_service.services.bookings import create_booking

    event_id = events["Intro to Python Workshop"]
    resource_id = resources["Seminar Room 101"]
    with event_db.session() as edb:
        event = edb.get(Event, event_id)
        start, end = event.start_time, event.end_time
    with resource_db.session() as db:
        exists = db.scalar(
            select(ResourceBooking.id).where(
                ResourceBooking.event_id == event_id,
                ResourceBooking.resource_id == resource_id,
                ResourceBooking.status == BookingStatus.CONFIRMED,
            )
        )
        if exists is None:
            create_booking(
                db,
                BookingCreate(
                    resource_id=resource_id,
                    event_id=event_id,
                    club_id=club_id,
                    booked_by_user_id=organiser_id,
                    start_time=start,
                    end_time=end,
                ),
            )
        label = "Seminar Room 101 -> Intro to Python Workshop"
        print(f"[{'new' if exists is None else 'ok '}] booking  {label}")


def seed_registrations(event_id: int, club_id: int, attendees: dict[str, int]) -> None:
    """Register demo students for the published workshop, each with a ticket."""
    from services.registration_service.database import db as registration_db
    from services.registration_service.models import Registration, RegistrationStatus, Ticket
    from services.registration_service.services.tickets import new_ticket_code

    with registration_db.session() as db:
        for email, user_id in attendees.items():
            exists = db.scalar(
                select(Registration.id).where(
                    Registration.event_id == event_id,
                    Registration.user_id == user_id,
                    Registration.status == RegistrationStatus.CONFIRMED,
                )
            )
            if exists is None:
                registration = Registration(
                    event_id=event_id,
                    club_id=club_id,
                    user_id=user_id,
                    status=RegistrationStatus.CONFIRMED,
                )
                registration.ticket = Ticket(ticket_code=new_ticket_code(), is_valid=True)
                db.add(registration)
            label = f"{email} -> Intro to Python Workshop"
            print(f"[{'new' if exists is None else 'ok '}] registration  {label}")
        db.commit()


PAST_EVENT_TITLE = "Data Science Bootcamp"


def seed_past_event(club_id: int, organiser_id: int, attendees: dict[str, int]) -> None:
    """A finished event with attendance, certificates and a survey, for demos.

    Normally an event can't be created in the past; the seed writes it directly so
    reports and feedback can be shown without waiting for an event to end.
    `member` has already given feedback; `student` can still do it.
    """
    from services.attendance_service.database import db as attendance_db
    from services.attendance_service.models import (
        Attendance,
        Certificate,
        CertificateStatus,
        CheckInMethod,
    )
    from services.attendance_service.services.certificates import new_certificate_uid
    from services.event_service.database import db as event_db
    from services.event_service.models import Event, EventStatus
    from services.feedback_service.database import db as feedback_db
    from services.feedback_service.models import Survey, SurveyResponse
    from services.registration_service.database import db as registration_db
    from services.registration_service.models import Registration, RegistrationStatus, Ticket
    from services.registration_service.services.tickets import new_ticket_code

    start = _days_ahead(-3, 13)
    end = start + timedelta(hours=3)
    with event_db.session() as db:
        event = db.scalar(
            select(Event).where(Event.club_id == club_id, Event.title == PAST_EVENT_TITLE)
        )
        if event is not None:
            print(f"[ok ] past event  {PAST_EVENT_TITLE} (attendance, certificates, survey)")
            return
        event = Event(
            club_id=club_id,
            title=PAST_EVENT_TITLE,
            description="A full-afternoon introduction to data analysis with Python and pandas.",
            location="Computer Lab 3",
            start_time=start,
            end_time=end,
            capacity=30,
            status=EventStatus.PUBLISHED,
            created_by_user_id=organiser_id,
            published_at=start - timedelta(days=14),
        )
        db.add(event)
        db.commit()
        event_id, event_title = event.id, event.title

    names = {"student@example.edu": "Noura Alshammari", "member@example.edu": "Fahad Aldossary"}
    checked_in_at = start - timedelta(minutes=10)
    with registration_db.session() as rdb, attendance_db.session() as adb:
        for email, user_id in attendees.items():
            registration = Registration(
                event_id=event_id,
                club_id=club_id,
                user_id=user_id,
                status=RegistrationStatus.CONFIRMED,
            )
            registration.ticket = Ticket(
                ticket_code=new_ticket_code(), is_valid=True, checked_in_at=checked_in_at
            )
            rdb.add(registration)
            rdb.flush()
            attendance = Attendance(
                event_id=event_id,
                club_id=club_id,
                registration_id=registration.id,
                user_id=user_id,
                ticket_code=registration.ticket.ticket_code,
                method=CheckInMethod.QR,
                checked_in_at=checked_in_at,
                checked_in_by_user_id=organiser_id,
            )
            # The PDF is rendered on the student's first download.
            attendance.certificate = Certificate(
                certificate_uid=new_certificate_uid(),
                event_id=event_id,
                user_id=user_id,
                status=CertificateStatus.PENDING,
                student_name=names.get(email, email),
                event_title=event_title,
                club_name="Computer Science Club",
                event_start=start,
                event_end=end,
            )
            adb.add(attendance)
        rdb.commit()
        adb.commit()

    with feedback_db.session() as fdb:
        survey = Survey(
            event_id=event_id,
            club_id=club_id,
            title="How was the Data Science Bootcamp?",
            description="Your answers help us plan the next bootcamp.",
            questions=[
                {
                    "id": "q1",
                    "text": "How useful was the content?",
                    "type": "rating",
                    "required": True,
                },
                {
                    "id": "q2",
                    "text": "What topic should we cover next?",
                    "type": "text",
                    "required": False,
                },
            ],
            is_open=True,
            created_by_user_id=organiser_id,
            event_title=event_title,
            club_name="Computer Science Club",
            event_end=end,
        )
        fdb.add(survey)
        fdb.flush()
        fdb.add(
            SurveyResponse(
                survey_id=survey.id,
                event_id=event_id,
                user_id=attendees["member@example.edu"],
                rating=4,
                comment="Great hands-on exercises, a bit fast at the end.",
                answers={"q1": 5, "q2": "Machine learning basics"},
            )
        )
        fdb.commit()
    print(f"[new] past event  {PAST_EVENT_TITLE} (attendance, certificates, survey)")


if __name__ == "__main__":
    sys.exit(main())
