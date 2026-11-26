"""Helpers for service test suites (imported only from tests/conftest.py files)."""

from collections.abc import Iterator

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from shared.config import get_settings
from shared.database import ServiceDatabase
from shared.security import create_access_token


def prepare_schema(db: ServiceDatabase) -> Iterator[None]:
    """Create a fresh schema for `db` in the test database; drop it afterwards."""
    db.bind(get_settings().database_url)
    try:
        db.drop_schema()
    except OperationalError as exc:
        pytest.exit(
            "Cannot connect to the test database. Create it (see README section 4.1) and set "
            f"TEST_DATABASE_URL in .env.\nDetails: {exc.orig}",
            returncode=1,
        )
    db.create_schema_and_tables()
    yield
    db.drop_schema()


def truncate_all(db: ServiceDatabase) -> None:
    """Empty every table of `db` and reset id sequences."""
    tables = ", ".join(f'{db.schema}."{t.name}"' for t in db.Base.metadata.sorted_tables)
    with db.engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


def bearer(user_id: int, role: str = "student", email: str | None = None) -> dict[str, str]:
    """Authorization header with a valid JWT for an arbitrary user id."""
    token, _ = create_access_token(user_id, role, email or f"user{user_id}@example.edu")
    return {"Authorization": f"Bearer {token}"}


SERVICE_KEY_HEADERS: dict[str, str] = {"X-Service-Key": "test-internal-service-key"}
