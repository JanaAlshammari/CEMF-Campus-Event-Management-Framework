"""Booking overview endpoints for System Administrators.

Clubs book and cancel resources through the Event service, which verifies the
user's club role first and then calls the internal endpoints in internal.py.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from services.resource_service.database import get_db
from services.resource_service.models import BookingStatus
from services.resource_service.routes.resources import validate_window
from services.resource_service.schemas.resources import BookingOut
from services.resource_service.services import bookings as booking_service
from shared.auth import CurrentUser, require_admin

router = APIRouter(prefix="/bookings", tags=["bookings"])


@router.get("", response_model=list[BookingOut])
def list_bookings(
    resource_id: int | None = None,
    event_id: int | None = None,
    club_id: int | None = None,
    status_filter: BookingStatus | None = None,
    start_time: datetime | None = Query(default=None, description="Window start (ISO, with tz)"),
    end_time: datetime | None = Query(default=None, description="Window end (ISO, with tz)"),
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[BookingOut]:
    """**Admin:** view all resource bookings, with optional filters."""
    validate_window(start_time, end_time)
    rows = booking_service.list_bookings(
        db,
        resource_id=resource_id,
        event_id=event_id,
        club_id=club_id,
        status=status_filter,
        start=start_time,
        end=end_time,
    )
    return [booking_service.to_booking_out(b) for b in rows]


@router.get("/{booking_id}", response_model=BookingOut)
def get_booking(
    booking_id: int,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> BookingOut:
    """**Admin:** view one booking."""
    return booking_service.to_booking_out(booking_service.get_booking(db, booking_id))


@router.post("/{booking_id}/cancel", response_model=BookingOut)
def cancel_booking(
    booking_id: int,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> BookingOut:
    """**Admin:** cancel any booking, freeing the time slot."""
    return booking_service.to_booking_out(booking_service.cancel_booking(db, booking_id))
