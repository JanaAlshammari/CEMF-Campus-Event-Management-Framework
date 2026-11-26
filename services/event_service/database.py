"""Database binding for the Event Management service (schema ``event_svc``)."""

from shared.config import SERVICE_SCHEMAS
from shared.database import ServiceDatabase

db = ServiceDatabase(SERVICE_SCHEMAS["event_service"])
Base = db.Base
get_db = db.get_db
