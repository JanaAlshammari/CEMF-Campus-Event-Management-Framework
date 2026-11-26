"""Database binding for the Registration & Ticketing service (schema ``registration_svc``)."""

from shared.config import SERVICE_SCHEMAS
from shared.database import ServiceDatabase

db = ServiceDatabase(SERVICE_SCHEMAS["registration_service"])
Base = db.Base
get_db = db.get_db


def table_ref(table_column: str) -> str:
    """Return a schema-qualified ``table.column`` reference for ForeignKey()."""
    return f"{db.schema}.{table_column}"
