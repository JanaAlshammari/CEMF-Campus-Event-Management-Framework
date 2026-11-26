"""Internal endpoints used by the Event Management service.

All routes require the ``X-Service-Key`` header. The Event service calls them
only after confirming that the user is a Club President / Committee Leader of
the event's club (or an admin).
"""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from services.resource_service.database import get_db
from services.resource_service.schemas.resources import (
    BookingCreate,
    BookingOut,
    CancelResult,
    TimeWindow,
)
from services.resource_service.services import bookings as booking_service
from shared.auth import require_service_key

router = APIRouter(
    prefix="/internal",
    tags=["internal (service-to-service)"],
    dependencies=[Depends(require_service_key)],
)


@router.post("/bookings", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
def create_booking(data: BookingCreate, db: Session = Depends(get_db)) -> BookingOut:
    """Book a resource for an event. Overlapping confirmed bookings -> `409 Conflict`."""
    return booking_service.to_booking_out(booking_service.create_booking(db, data))


@router.get("/events/{event_id}/bookings", response_model=list[BookingOut])
def list_event_bookings(event_id: int, db: Session = Depends(get_db)) -> list[BookingOut]:
    """All bookings (confirmed and cancelled) of an event."""
    return [
        booking_service.to_booking_out(b)
        for b in booking_service.list_bookings(db, event_id=event_id)
    ]


@router.post("/events/{event_id}/bookings/{booking_id}/cancel", response_model=BookingOut)
def cancel_event_booking(
    event_id: int, booking_id: int, db: Session = Depends(get_db)
) -> BookingOut:
    """Cancel one booking of an event (404 if it belongs to another event)."""
    booking = booking_service.cancel_booking(db, booking_id, event_id=event_id)
    return booking_service.to_booking_out(booking)


@router.post("/events/{event_id}/bookings/cancel", response_model=CancelResult)
def cancel_all_event_bookings(event_id: int, db: Session = Depends(get_db)) -> CancelResult:
    """Cascade: the event was cancelled, so release all of its resources."""
    return CancelResult(cancelled=booking_service.cancel_event_bookings(db, event_id))


@router.post("/events/{event_id}/bookings/reschedule", response_model=list[BookingOut])
def reschedule_event_bookings(
    event_id: int, window: TimeWindow, db: Session = Depends(get_db)
) -> list[BookingOut]:
    """Move all of an event's bookings to its new time: all succeed or none (`409`)."""
    booking_service.reschedule_event_bookings(db, event_id, window.start_time, window.end_time)
    return [
        booking_service.to_booking_out(b)
        for b in booking_service.list_bookings(db, event_id=event_id)
    ]
