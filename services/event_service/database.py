"""Database binding for the Event Management service (schema ``event_svc``)."""

from shared.config import SERVICE_SCHEMAS
from shared.database import ServiceDatabase

db = ServiceDatabase(
    SERVICE_SCHEMAS["event_service"],
    # added to an existing table, so init_db must create it there too
    replace_constraints=("ck_events_volunteer_hours_range",),
)
Base = db.Base
get_db = db.get_db
