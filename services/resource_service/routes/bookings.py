"""Booking overview and approval endpoints for System Administrators.

Clubs request and cancel resources through the Event service, which verifies the
user's club role first and then calls the internal endpoints in internal.py. Admins
approve or reject the pending requests here; the club is notified of the decision.
"""

import logging
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy.orm import Session

from services.resource_service.database import get_db
from services.resource_service.models import BookingStatus
from services.resource_service.routes.resources import validate_window
from services.resource_service.schemas.resources import BookingDecision, BookingOut
from services.resource_service.services import bookings as booking_service
from shared.auth import CurrentUser, require_admin
from shared.clients import ClubGateway, get_club_gateway
from shared.errors import AppError

logger = logging.getLogger("cemf.resources")

router = APIRouter(prefix="/bookings", tags=["bookings"])


def notify_decision(club_gw: ClubGateway, booking: BookingOut) -> None:
    """Tell the club about an approval or rejection (background task, best effort)."""
    try:
        club_gw.notify_booking_decision(
            booking.club_id,
            booking_id=booking.id,
            approved=booking.status == BookingStatus.CONFIRMED,
            resource_name=booking.resource_name,
            start_time=booking.start_time,
            end_time=booking.end_time,
            booked_by_user_id=booking.booked_by_user_id,
            note=booking.decision_note,
        )
    except AppError:
        logger.exception("Could not notify club %s about booking %s", booking.club_id, booking.id)


@router.get("", response_model=list[BookingOut])
def list_bookings(
    resource_id: int | None = None,
    event_id: int | None = None,
    club_id: int | None = None,
    status_filter: BookingStatus | None = Query(
        default=None, description="pending (the approval queue), confirmed, rejected, cancelled"
    ),
    start_time: datetime | None = Query(default=None, description="Window start (ISO, with tz)"),
    end_time: datetime | None = Query(default=None, description="Window end (ISO, with tz)"),
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[BookingOut]:
    """**Admin:** view all resource bookings and requests, with optional filters."""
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


@router.post("/{booking_id}/approve", response_model=BookingOut)
def approve_booking(
    booking_id: int,
    background: BackgroundTasks,
    data: BookingDecision | None = None,
    admin: CurrentUser = Depends(require_admin),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> BookingOut:
    """**Admin:** approve a pending request. `409 resource_busy` / `insufficient_quantity`
    if the resource is no longer free then; `409 not_pending` if already decided."""
    booking = booking_service.to_booking_out(
        booking_service.approve_booking(db, booking_id, admin.id, data.note if data else None)
    )
    background.add_task(notify_decision, club_gw, booking)
    return booking


@router.post("/{booking_id}/reject", response_model=BookingOut)
def reject_booking(
    booking_id: int,
    background: BackgroundTasks,
    data: BookingDecision | None = None,
    admin: CurrentUser = Depends(require_admin),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> BookingOut:
    """**Admin:** reject a pending request, with an optional `note` to the club."""
    booking = booking_service.to_booking_out(
        booking_service.reject_booking(db, booking_id, admin.id, data.note if data else None)
    )
    background.add_task(notify_decision, club_gw, booking)
    return booking


@router.post("/{booking_id}/cancel", response_model=BookingOut)
def cancel_booking(
    booking_id: int,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> BookingOut:
    """**Admin:** cancel any booking or request, freeing the time slot."""
    return booking_service.to_booking_out(booking_service.cancel_booking(db, booking_id))
