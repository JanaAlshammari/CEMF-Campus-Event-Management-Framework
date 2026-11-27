"""Internal endpoints used by the Event Management service (``X-Service-Key`` required)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from services.registration_service.database import get_db
from services.registration_service.schemas.registrations import (
    CancelResult,
    CapacityCheck,
    CapacityCheckOut,
    TicketCheckIn,
    TicketCheckOut,
)
from services.registration_service.services import registrations as registration_service
from shared.auth import require_service_key

router = APIRouter(
    prefix="/internal",
    tags=["internal (service-to-service)"],
    dependencies=[Depends(require_service_key)],
)


@router.post("/events/{event_id}/registrations/cancel", response_model=CancelResult)
def cancel_event_registrations(event_id: int, db: Session = Depends(get_db)) -> CancelResult:
    """Cascade: the event was cancelled. Cancels all confirmed registrations and
    invalidates their tickets (safe to repeat)."""
    return CancelResult(cancelled=registration_service.cancel_event_registrations(db, event_id))


@router.put("/events/{event_id}/capacity", response_model=CapacityCheckOut)
def set_capacity(
    event_id: int, data: CapacityCheck, db: Session = Depends(get_db)
) -> CapacityCheckOut:
    """Set the event's seat limit (called by the Event service on every capacity change).

    `409` if more students are already registered than the new capacity.
    """
    registered = registration_service.set_capacity(db, event_id, data.capacity)
    return CapacityCheckOut(event_id=event_id, capacity=data.capacity, registered=registered)


@router.post("/tickets/check-in", response_model=TicketCheckOut)
def check_in_ticket(data: TicketCheckIn, db: Session = Depends(get_db)) -> TicketCheckOut:
    """Validate a ticket for an event (exists, right event, not cancelled, not used) and
    mark it checked in exactly once. Always 200; the outcome is in `result`."""
    return registration_service.check_in_ticket(db, data.ticket_code, data.event_id)
