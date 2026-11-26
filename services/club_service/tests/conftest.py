"""Fixtures for Club & Membership service tests (uses the cemf_test database)."""

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from services.club_service.database import db
from services.club_service.main import app
from services.club_service.models import (
    Club,
    ClubRole,
    GlobalRole,
    Membership,
    MembershipStatus,
    User,
)
from shared.security import create_access_token, hash_password
from shared.testing import prepare_schema, truncate_all

PASSWORD = "Passw0rd123"


@pytest.fixture(scope="session", autouse=True)
def club_schema() -> Iterator[None]:
    """Create a fresh club_svc schema in the test database for the session."""
    yield from prepare_schema(db)


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Empty every table after each test so tests are independent."""
    yield
    truncate_all(db)


@pytest.fixture
def session() -> Iterator[Session]:
    """A database session for arranging test data directly."""
    s = db.session()
    yield s
    s.close()


@pytest.fixture
def client() -> TestClient:
    """HTTP client for the Club service app."""
    return TestClient(app)


@pytest.fixture
def make_user(session: Session) -> Callable[..., User]:
    """Factory that inserts a user directly into the database."""
    counter = {"n": 0}

    def _make(
        role: GlobalRole = GlobalRole.STUDENT,
        email: str | None = None,
        full_name: str = "Test User",
        is_active: bool = True,
    ) -> User:
        counter["n"] += 1
        user = User(
            email=email or f"user{counter['n']}@example.edu",
            full_name=full_name,
            password_hash=hash_password(PASSWORD),
            role=role,
            is_active=is_active,
        )
        session.add(user)
        session.commit()
        return user

    return _make


@pytest.fixture
def make_club(session: Session) -> Callable[..., Club]:
    """Factory that inserts a club directly into the database."""
    counter = {"n": 0}

    def _make(name: str | None = None, is_active: bool = True) -> Club:
        counter["n"] += 1
        club = Club(
            name=name or f"Club {counter['n']}", description="", activities="", is_active=is_active
        )
        session.add(club)
        session.commit()
        return club

    return _make


@pytest.fixture
def add_member(session: Session) -> Callable[..., Membership]:
    """Factory that inserts a membership with a given status and club role."""

    def _add(
        user: User,
        club: Club,
        club_role: ClubRole = ClubRole.MEMBER,
        status: MembershipStatus = MembershipStatus.ACCEPTED,
    ) -> Membership:
        membership = Membership(
            user_id=user.id, club_id=club.id, status=status, club_role=club_role
        )
        session.add(membership)
        session.commit()
        return membership

    return _add


def auth(user: User) -> dict[str, str]:
    """Authorization header for `user`."""
    token, _ = create_access_token(user.id, user.role.value, user.email)
    return {"Authorization": f"Bearer {token}"}
