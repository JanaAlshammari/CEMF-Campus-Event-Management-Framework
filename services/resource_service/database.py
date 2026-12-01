"""Database binding for the Resource & Equipment service (schema ``resource_svc``).

``btree_gist`` lets PostgreSQL enforce "no overlapping bookings for the same
resource" with an exclusion constraint (see models/booking.py). It is a
trusted extension, so the database owner (``cemf_user``) can create it.
"""

from shared.config import SERVICE_SCHEMAS
from shared.database import ServiceDatabase

db = ServiceDatabase(
    SERVICE_SCHEMAS["resource_service"],
    extensions=("btree_gist",),
    # added or changed with equipment quantities (re-created on existing tables)
    replace_constraints=(
        "ex_resource_bookings_no_overlap",
        "ck_resources_quantity_positive",
        "ck_resource_bookings_quantity_positive",
    ),
)
Base = db.Base
get_db = db.get_db


def table_ref(table_column: str) -> str:
    """Return a schema-qualified ``table.column`` reference for ForeignKey()."""
    return f"{db.schema}.{table_column}"
