"""Booking requests, approval and atomic reservation of venues and equipment.

A club's organiser requests a resource for an event (through the Event service) for
a time slot that includes setup before the event and clean-up after it. The request
is **pending** until an admin approves it (requests made by an admin are approved
straight away). Only approved (`confirmed`) bookings hold the slot, so the same room
or equipment can be booked again by another event once an earlier slot ends.

A request is refused (409) when the resource is already taken, or not enough units
of a piece of equipment are free, at that time. Approval checks again, because
another request may have been approved for the same time in the meantime.

Double-booking is prevented in two layers, both inside PostgreSQL:

1. **Row lock + check in one transaction.** Before checking, we
   ``SELECT ... FOR UPDATE`` the resource row. Concurrent requests or approvals for
   the same resource wait for each other, so the "is it free?" check and the write
   happen as one atomic step. Losers get a clear ``409 Conflict``.
2. **Exclusion constraint** ``ex_resource_bookings_no_overlap`` on the table: even a
   code path that skipped step 1 can't store overlapping approved bookings of a
   venue (or of equipment with a single unit); the violation is turned into ``409``.
"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from services.resource_service.models import (
    ACTIVE_STATUSES,
    BookingStatus,
    Resource,
    ResourceBooking,
)
from services.resource_service.schemas.resources import BookingCreate, BookingOut
from services.resource_service.services.resources import approved_bookings, peak_usage
from shared.database import utcnow
from shared.errors import BadRequestError, ConflictError, NotFoundError

_RACE_MESSAGE = "This resource was just booked for an overlapping time. Choose another time."


def to_booking_out(booking: ResourceBooking) -> BookingOut:
    """Convert a booking (with its resource loaded) to the response schema."""
    return BookingOut(
        id=booking.id,
        resource_id=booking.resource_id,
        resource_name=booking.resource.name,
        resource_type=booking.resource.resource_type,
        resource_location=booking.resource.location,
        event_id=booking.event_id,
        club_id=booking.club_id,
        booked_by_user_id=booking.booked_by_user_id,
        start_time=booking.start_time,
        end_time=booking.end_time,
        quantity=booking.quantity,
        status=booking.status,
        notes=booking.notes,
        created_at=booking.created_at,
        cancelled_at=booking.cancelled_at,
        decided_at=booking.decided_at,
        decided_by_user_id=booking.decided_by_user_id,
        decision_note=booking.decision_note,
    )


def _lock_resource(db: Session, resource_id: int) -> Resource:
    """Lock the resource row for the rest of the transaction (serialises its bookings)."""
    resource = db.scalar(select(Resource).where(Resource.id == resource_id).with_for_update())
    if resource is None:
        raise NotFoundError("Resource not found")
    return resource


def _fmt(when: datetime) -> str:
    return when.isoformat()


def check_free(
    db: Session,
    resource: Resource,
    start: datetime,
    end: datetime,
    quantity: int,
    *,
    ignore_event_id: int | None = None,
    ignore_booking_id: int | None = None,
) -> None:
    """Raise 409 unless `quantity` units of `resource` are free for [start, end).

    Only approved bookings count; call with the resource row locked.
    """
    taken = approved_bookings(
        db,
        [resource.id],
        start,
        end,
        ignore_event_id=ignore_event_id,
        ignore_booking_id=ignore_booking_id,
    ).get(resource.id, [])
    if resource.quantity == 1 or resource.is_venue:
        if taken:
            clash = taken[0]
            raise ConflictError(
                f"{resource.name} is already booked from {_fmt(clash.start_time)} "
                f"to {_fmt(clash.end_time)}",
                reason="resource_busy",
            )
        return
    free = resource.quantity - peak_usage(taken, start, end)
    if quantity > free:
        raise ConflictError(
            f"Only {max(free, 0)} of {resource.quantity} {resource.name} are free at that "
            f"time ({quantity} requested)",
            reason="insufficient_quantity",
        )


def _check_quantity(resource: Resource, quantity: int) -> None:
    if resource.is_venue and quantity != 1:
        raise BadRequestError("Venues are booked whole: request a quantity of 1")
    if quantity > resource.quantity:
        raise BadRequestError(
            f"Only {resource.quantity} {resource.name} exist in the inventory",
            reason="insufficient_quantity",
        )


def create_booking(db: Session, data: BookingCreate) -> ResourceBooking:
    """Request a resource for an event's slot. Approved at once with `auto_approve`.

    400: past slot, inactive resource or more units than exist; 409: the resource is
    taken (or not enough units are free) at that time, or it's already requested for
    this event.
    """
    if data.start_time <= utcnow():
        raise BadRequestError("Bookings must start in the future")
    resource = _lock_resource(db, data.resource_id)
    try:
        if not resource.is_active:
            raise BadRequestError("This resource is no longer available for booking")
        _check_quantity(resource, data.quantity)
        existing = db.scalar(
            select(ResourceBooking).where(
                ResourceBooking.resource_id == resource.id,
                ResourceBooking.event_id == data.event_id,
                ResourceBooking.status.in_(ACTIVE_STATUSES),
            )
        )
        if existing is not None:
            raise ConflictError(
                f"{resource.name} is already requested for this event", reason="already_requested"
            )
        check_free(db, resource, data.start_time, data.end_time, data.quantity)
    except Exception:
        db.rollback()
        raise

    now = utcnow()
    booking = ResourceBooking(
        resource_id=resource.id,
        event_id=data.event_id,
        club_id=data.club_id,
        booked_by_user_id=data.booked_by_user_id,
        start_time=data.start_time,
        end_time=data.end_time,
        quantity=data.quantity,
        is_exclusive=resource.quantity == 1,
        notes=data.notes,
        status=BookingStatus.CONFIRMED if data.auto_approve else BookingStatus.PENDING,
        decided_at=now if data.auto_approve else None,
        decided_by_user_id=data.booked_by_user_id if data.auto_approve else None,
    )
    db.add(booking)
    _commit_or_conflict(db)
    return get_booking(db, booking.id)


def _commit_or_conflict(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:  # exclusion constraint: last line of defence
        db.rollback()
        raise ConflictError(_RACE_MESSAGE, reason="resource_busy") from exc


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
    """Filter bookings (admin overview and approval queue, event and club lists)."""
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


# ---------------------------------------------------------------- admin decisions


def _pending_or_409(booking: ResourceBooking) -> None:
    if booking.status != BookingStatus.PENDING:
        raise ConflictError(
            f"Only pending requests can be decided (this one is {booking.status})",
            reason="not_pending",
        )


def approve_booking(
    db: Session, booking_id: int, admin_id: int, note: str | None = None
) -> ResourceBooking:
    """Admin approves a pending request if the resource is still free (409 otherwise)."""
    booking = get_booking(db, booking_id)
    _pending_or_409(booking)
    resource = _lock_resource(db, booking.resource_id)
    try:
        db.refresh(booking)  # the status may have changed while we waited for the lock
        _pending_or_409(booking)
        if booking.start_time <= utcnow():
            raise BadRequestError("This request's time has already started; reject it instead")
        if not resource.is_active:
            raise BadRequestError("This resource is no longer available for booking")
        _check_quantity(resource, booking.quantity)
        check_free(
            db,
            resource,
            booking.start_time,
            booking.end_time,
            booking.quantity,
            ignore_booking_id=booking.id,
        )
    except Exception:
        db.rollback()
        raise
    booking.status = BookingStatus.CONFIRMED
    booking.is_exclusive = resource.quantity == 1
    booking.decided_at = utcnow()
    booking.decided_by_user_id = admin_id
    booking.decision_note = note
    _commit_or_conflict(db)
    return get_booking(db, booking.id)


def reject_booking(
    db: Session, booking_id: int, admin_id: int, note: str | None = None
) -> ResourceBooking:
    """Admin rejects a pending request, optionally saying why."""
    booking = get_booking(db, booking_id)
    _pending_or_409(booking)
    booking.status = BookingStatus.REJECTED
    booking.decided_at = utcnow()
    booking.decided_by_user_id = admin_id
    booking.decision_note = note
    db.commit()
    return get_booking(db, booking.id)


# ---------------------------------------------------------------- cancellation


def cancel_booking(db: Session, booking_id: int, event_id: int | None = None) -> ResourceBooking:
    """Cancel an approved booking or withdraw a pending request (frees the slot).
    Cancelling twice, or a rejected request, changes nothing.

    When `event_id` is given, the booking must belong to that event (404 otherwise).
    """
    booking = get_booking(db, booking_id)
    if event_id is not None and booking.event_id != event_id:
        raise NotFoundError("Booking not found for this event")
    if booking.status in ACTIVE_STATUSES:
        booking.status = BookingStatus.CANCELLED
        booking.cancelled_at = utcnow()
        db.commit()
    return booking


def cancel_event_bookings(db: Session, event_id: int) -> int:
    """Cancel every approved booking and pending request of an event (event cancelled)."""
    bookings = db.scalars(
        select(ResourceBooking).where(
            ResourceBooking.event_id == event_id,
            ResourceBooking.status.in_(ACTIVE_STATUSES),
        )
    ).all()
    now = utcnow()
    for booking in bookings:
        booking.status = BookingStatus.CANCELLED
        booking.cancelled_at = now
    db.commit()
    return len(bookings)


def reschedule_event_bookings(
    db: Session,
    event_id: int,
    start: datetime,
    end: datetime,
    previous_start: datetime | None = None,
    previous_end: datetime | None = None,
) -> int:
    """Move an event's approved bookings and pending requests with the event.

    With the event's previous time, each booking moves by the same amount as the
    event's start and end, so its setup and clean-up time stay the same; otherwise
    every booking takes the new window. All succeed or none (409 if an approved
    booking's resource is taken at the new time). Resources are locked in id order
    so two reschedules can't deadlock.
    """
    bookings = db.scalars(
        select(ResourceBooking)
        .where(
            ResourceBooking.event_id == event_id,
            ResourceBooking.status.in_(ACTIVE_STATUSES),
        )
        .order_by(ResourceBooking.resource_id)
    ).all()
    if not bookings:
        return 0
    shift_start = start - previous_start if previous_start else None
    shift_end = end - previous_end if previous_end else None

    def new_window(b: ResourceBooking) -> tuple[datetime, datetime]:
        if shift_start is None or shift_end is None:
            return start, end
        s, e = b.start_time + shift_start, b.end_time + shift_end
        return (s, e) if e > s else (s, s + timedelta(minutes=1))

    windows = {b.id: new_window(b) for b in bookings}
    if min(s for s, _ in windows.values()) <= utcnow():
        raise BadRequestError("The booked slots (including setup time) must start in the future")
    try:
        for booking in bookings:
            resource = _lock_resource(db, booking.resource_id)
            s, e = windows[booking.id]
            if booking.status == BookingStatus.CONFIRMED:
                check_free(db, resource, s, e, booking.quantity, ignore_event_id=event_id)
            booking.start_time, booking.end_time = s, e
    except Exception:
        db.rollback()
        raise
    _commit_or_conflict(db)
    return len(bookings)
