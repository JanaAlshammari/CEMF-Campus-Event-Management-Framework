"""Create demo accounts and sample clubs. Safe to run more than once.

Usage (after `python -m scripts.init_db`):
    python -m scripts.seed

All demo accounts use the password in SEED_DEFAULT_PASSWORD (.env).
Existing records are left as they are (nothing is duplicated or overwritten).
"""

import sys
from dataclasses import dataclass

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

    print("\nSeed complete. Log in with any demo email and the SEED_DEFAULT_PASSWORD value.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
