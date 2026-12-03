"""Internal endpoints used by other services (``X-Service-Key`` required)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from services.event_service.database import get_db
from services.event_service.schemas.events import EventLookup, EventOut
from services.event_service.services import events as event_service
from shared.auth import require_service_key

router = APIRouter(
    prefix="/internal",
    tags=["internal (service-to-service)"],
    dependencies=[Depends(require_service_key)],
)


@router.post("/events/lookup", response_model=list[EventOut])
def lookup_events(data: EventLookup, db: Session = Depends(get_db)) -> list[EventOut]:
    """Events by id, whatever their status (unknown ids are left out). The Attendance
    service uses it to add up students' volunteer hours."""
    return [event_service.to_event_out(e) for e in event_service.lookup_events(db, data.event_ids)]
