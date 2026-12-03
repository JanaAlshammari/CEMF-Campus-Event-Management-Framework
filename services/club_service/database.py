"""Database binding for the Club & Membership service (schema ``club_svc``)."""

from shared.config import SERVICE_SCHEMAS
from shared.database import ServiceDatabase

db = ServiceDatabase(
    SERVICE_SCHEMAS["club_service"],
    # added to an existing table, so init_db must create it there too
    replace_constraints=("ck_users_national_id_digits", "ck_clubs_registration_window"),
)
Base = db.Base
get_db = db.get_db


def table_ref(table_column: str) -> str:
    """Return a schema-qualified ``table.column`` reference for ForeignKey()."""
    return f"{db.schema}.{table_column}"
