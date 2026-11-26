"""Atomic resource booking.

Double-booking is prevented in two layers, both inside PostgreSQL:

1. **Row lock + check in one transaction.** Before checking for overlaps we
   ``SELECT ... FOR UPDATE`` the resource row. Concurrent requests for the same
   resource wait for each other, so the "is it free?" check and the insert
   happen as one atomic step. Losers get a clear ``409 Conflict``.
2. **Exclusion constraint** ``ex_resource_bookings_no_overlap`` on the table.
   Even a code path that skipped step 1 can't store overlapping confirmed
   bookings; the violation is also turned into ``409``.
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from services.resource_service.models import BookingStatus, Resource, ResourceBooking
from services.resource_service.schemas.resources import BookingCreate, BookingOut
from services.resource_service.services.resources import overlaps
from shared.database import utcnow
from shared.errors import BadRequestError, ConflictError, NotFoundError

_RACE_MESSAGE = "This resource was just booked for an overlapping time. Choose another time."


def to_booking_out(booking: ResourceBooking) -> BookingOut:
    """Convert a booking (with its resource loaded) to the response schema."""
    return BookingOut(
        id=booking.id,
        resource_id=booking.resource_id,
        resource_name=booking.resource.name,
        event_id=booking.event_id,
        club_id=booking.club_id,
        booked_by_user_id=booking.booked_by_user_id,
        start_time=booking.start_time,
        end_time=booking.end_time,
        status=booking.status,
        notes=booking.notes,
        created_at=booking.created_at,
        cancelled_at=booking.cancelled_at,
    )


def _lock_resource(db: Session, resource_id: int) -> Resource:
    """Lock the resource row for the rest of the transaction (serialises its bookings)."""
    resource = db.scalar(select(Resource).where(Resource.id == resource_id).with_for_update())
    if resource is None:
        raise NotFoundError("Resource not found")
    return resource


def _find_conflict(
    db: Session,
    resource_id: int,
    start: datetime,
    end: datetime,
    ignore_event_id: int | None = None,
) -> ResourceBooking | None:
    """Return a confirmed booking of this resource that overlaps [start, end), if any."""
    query = select(ResourceBooking).where(
        ResourceBooking.resource_id == resource_id, overlaps(start, end)
    )
    if ignore_event_id is not None:
        query = query.where(ResourceBooking.event_id != ignore_event_id)
    return db.scalar(query.order_by(ResourceBooking.start_time).limit(1))


def _conflict_error(resource: Resource, clash: ResourceBooking) -> ConflictError:
    """Build a readable 409 message for an overlap."""
    return ConflictError(
        f"{resource.name} is already booked from {clash.start_time.isoformat()} "
        f"to {clash.end_time.isoformat()}"
    )


def create_booking(db: Session, data: BookingCreate) -> ResourceBooking:
    """Book a resource atomically. Overlap -> 409; inactive resource or past time -> 400."""
    if data.start_time <= utcnow():
        raise BadRequestError("Bookings must start in the future")
    resource = _lock_resource(db, data.resource_id)
    if not resource.is_active:
        db.rollback()
        raise BadRequestError("This resource is no longer available for booking")

    existing = db.scalar(
        select(ResourceBooking).where(
            ResourceBooking.resource_id == resource.id,
            ResourceBooking.event_id == data.event_id,
            ResourceBooking.status == BookingStatus.CONFIRMED,
        )
    )
    if existing is not None:
        db.rollback()
        raise ConflictError(f"{resource.name} is already booked for this event")

    clash = _find_conflict(db, resource.id, data.start_time, data.end_time)
    if clash is not None:
        db.rollback()
        raise _conflict_error(resource, clash)

    booking = ResourceBooking(
        resource_id=resource.id,
        event_id=data.event_id,
        club_id=data.club_id,
        booked_by_user_id=data.booked_by_user_id,
        start_time=data.start_time,
        end_time=data.end_time,
        notes=data.notes,
        status=BookingStatus.CONFIRMED,
    )
    db.add(booking)
    try:
        db.commit()
    except IntegrityError as exc:  # exclusion constraint: last line of defence
        db.rollback()
        raise ConflictError(_RACE_MESSAGE) from exc
    return get_booking(db, booking.id)


def get_booking(db: Session, booking_id: int) -> ResourceBooking:
    """Return a booking with its resource, or raise 404."""
    booking = db.scalar(
        select(ResourceBooking)
        .options(joinedload(ResourceBooking.resource))
        .where(ResourceBooking.id == booking_id)
    )
    if booking is None:
        raise NotFoundError("Booking not found")
    return booking


def list_bookings(
    db: Session,
    *,
    resource_id: int | None = None,
    event_id: int | None = None,
    club_id: int | None = None,
    status: BookingStatus | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[ResourceBooking]:
    """Filter bookings (admin overview, event booking lists)."""
    query = select(ResourceBooking).options(joinedload(ResourceBooking.resource))
    if resource_id is not None:
        query = query.where(ResourceBooking.resource_id == resource_id)
    if event_id is not None:
        query = query.where(ResourceBooking.event_id == event_id)
    if club_id is not None:
        query = query.where(ResourceBooking.club_id == club_id)
    if status is not None:
        query = query.where(ResourceBooking.status == status)
    if start is not None:
        query = query.where(ResourceBooking.end_time > start)
    if end is not None:
        query = query.where(ResourceBooking.start_time < end)
    return list(db.scalars(query.order_by(ResourceBooking.start_time)).all())


def cancel_booking(db: Session, booking_id: int, event_id: int | None = None) -> ResourceBooking:
    """Cancel one booking, freeing its time slot. Cancelling twice is harmless.

    When `event_id` is given, the booking must belong to that event (404 otherwise).
    """
    booking = get_booking(db, booking_id)
    if event_id is not None and booking.event_id != event_id:
        raise NotFoundError("Booking not found for this event")
    if booking.status == BookingStatus.CONFIRMED:
        booking.status = BookingStatus.CANCELLED
        booking.cancelled_at = utcnow()
        db.commit()
    return booking


def cancel_event_bookings(db: Session, event_id: int) -> int:
    """Cancel every confirmed booking of an event (event cancelled). Returns the count."""
    bookings = db.scalars(
        select(ResourceBooking).where(
            ResourceBooking.event_id == event_id,
            ResourceBooking.status == BookingStatus.CONFIRMED,
        )
    ).all()
    now = utcnow()
    for booking in bookings:
        booking.status = BookingStatus.CANCELLED
        booking.cancelled_at = now
    db.commit()
    return len(bookings)


def reschedule_event_bookings(db: Session, event_id: int, start: datetime, end: datetime) -> int:
    """Move all confirmed bookings of an event to a new window: all succeed or none (409).

    Resources are locked in id order so two reschedules can't deadlock.
    """
    bookings = db.scalars(
        select(ResourceBooking)
        .where(
            ResourceBooking.event_id == event_id,
            ResourceBooking.status == BookingStatus.CONFIRMED,
        )
        .order_by(ResourceBooking.resource_id)
    ).all()
    if not bookings:
        return 0
    if start <= utcnow():
        raise BadRequestError("Bookings must start in the future")

    for booking in bookings:
        resource = _lock_resource(db, booking.resource_id)
        clash = _find_conflict(db, resource.id, start, end, ignore_event_id=event_id)
        if clash is not None:
            db.rollback()
            raise _conflict_error(resource, clash)
        booking.start_time = start
        booking.end_time = end
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(_RACE_MESSAGE) from exc
    return len(bookings)
