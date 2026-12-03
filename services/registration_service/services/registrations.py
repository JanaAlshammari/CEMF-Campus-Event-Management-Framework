"""Registration rules: seat capacity, one seat per student, tickets, cancellation.

Capacity under concurrency
--------------------------
Each event has a seat row in this service (``EventSeats``: capacity + closed flag).
Every operation that depends on the number of confirmed seats - registering,
changing capacity, cancelling the event - runs in one transaction that locks that
row with ``SELECT ... FOR UPDATE``, then counts and writes. Two students can never
both take the last seat, and no call to another service happens while the lock is
held, so each critical section is only a few milliseconds of database work.

Inside one service process, requests for the same event also queue on an
in-process lock *before* taking a database connection. Without this, a burst of
registrations parks every pooled connection in a lock wait and starves all other
requests (found by the 100-user load test). The row lock still protects
correctness across several processes.

The Event service supplies the capacity: the seat row is created from the event's
capacity on the first registration, and every later change goes through
`set_capacity`, which refuses a capacity below the number already registered.
"""

import threading

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from services.registration_service.models import (
    CancelReason,
    EventSeats,
    Registration,
    RegistrationStatus,
    Ticket,
)
from services.registration_service.schemas.registrations import (
    AttendeeOut,
    RegistrationOut,
    SeatsOut,
    TicketBrief,
    TicketCheckOut,
    TicketCheckResult,
    TicketOut,
)
from services.registration_service.services.gateways import ClubGateway, EventGateway
from services.registration_service.services.tickets import (
    new_ticket_code,
    normalize_ticket_code,
    qr_png_data_uri,
)
from shared.auth import CurrentUser, GlobalRole
from shared.database import utcnow
from shared.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError

_DUPLICATE = "You are already registered for this event"
_TICKET_CODE_ATTEMPTS = 3


# ---------------------------------------------------------------- helpers


# Striped in-process locks: requests for the same event wait here (without holding a
# database connection) before taking the row lock.
_PROCESS_LOCKS = [threading.Lock() for _ in range(64)]


def process_lock(event_id: int) -> threading.Lock:
    """The in-process lock that serialises work on one event inside this process."""
    return _PROCESS_LOCKS[event_id % len(_PROCESS_LOCKS)]


def lock_seats(db: Session, event_id: int, capacity: int | None) -> EventSeats:
    """Create the event's seat row if needed (with `capacity`) and lock it until the
    current transaction ends."""
    db.execute(
        insert(EventSeats)
        .values(event_id=event_id, capacity=capacity, is_closed=False)
        .on_conflict_do_nothing(index_elements=["event_id"])
    )
    return db.scalar(select(EventSeats).where(EventSeats.event_id == event_id).with_for_update())


def count_confirmed(db: Session, event_id: int) -> int:
    """Number of seats currently taken."""
    return (
        db.scalar(
            select(func.count())
            .select_from(Registration)
            .where(
                Registration.event_id == event_id,
                Registration.status == RegistrationStatus.CONFIRMED,
            )
        )
        or 0
    )


def to_registration_out(registration: Registration) -> RegistrationOut:
    """Convert a registration (with its ticket loaded) to the response schema."""
    ticket = registration.ticket
    return RegistrationOut(
        id=registration.id,
        event_id=registration.event_id,
        club_id=registration.club_id,
        user_id=registration.user_id,
        status=registration.status,
        created_at=registration.created_at,
        cancelled_at=registration.cancelled_at,
        cancel_reason=registration.cancel_reason,
        ticket=TicketBrief(
            ticket_code=ticket.ticket_code,
            is_valid=ticket.is_valid,
            checked_in_at=ticket.checked_in_at,
        ),
    )


def _load(db: Session, registration_id: int) -> Registration:
    """Return a registration with its ticket, or raise 404."""
    registration = db.scalar(
        select(Registration)
        .options(joinedload(Registration.ticket))
        .where(Registration.id == registration_id)
    )
    if registration is None:
        raise NotFoundError("Registration not found")
    return registration


def _cancel(registration: Registration, reason: CancelReason) -> None:
    """Cancel a registration and invalidate its ticket (no commit)."""
    now = utcnow()
    registration.status = RegistrationStatus.CANCELLED
    registration.cancelled_at = now
    registration.cancel_reason = reason
    registration.ticket.is_valid = False
    registration.ticket.invalidated_at = now


# ---------------------------------------------------------------- students


def register(db: Session, event_gw: EventGateway, user: CurrentUser, event_id: int) -> Registration:
    """Register a student for a published, upcoming event and issue a ticket.

    Errors: 403 not a student · 404 unknown/unpublished event · 400 cancelled,
    started or full event · 409 already registered.
    """
    if user.role != GlobalRole.STUDENT:
        raise ForbiddenError("Only students can register for events")

    event = event_gw.get_event(event_id, user.token)  # 404 for drafts the student can't see
    if event.status == "cancelled":
        raise BadRequestError("This event has been cancelled")
    if event.status != "published":
        raise BadRequestError("Registration is not open for this event")
    if event.start_time <= utcnow():
        raise BadRequestError("Registration has closed because the event has started")

    for attempt in range(_TICKET_CODE_ATTEMPTS):
        try:
            with process_lock(event_id):
                # The committed objects are complete (ticket included), so no re-query.
                return _register_locked(db, event_id, event.club_id, event.capacity, user)
        except IntegrityError as exc:
            db.rollback()
            if "uq_registrations_one_active_per_student" in str(exc.orig):
                raise ConflictError(_DUPLICATE) from exc
            if attempt == _TICKET_CODE_ATTEMPTS - 1:  # repeated ticket-code collision
                raise
        except Exception:
            db.rollback()
            raise
    raise AssertionError("unreachable")


def _register_locked(
    db: Session, event_id: int, club_id: int, capacity: int | None, user: CurrentUser
) -> Registration:
    """The critical section of `register`: lock the seat row, check, insert, commit.

    Any failure rolls back here, so the row lock is released before the next request
    for this event is let through.
    """
    try:
        return _insert_registration(db, event_id, club_id, capacity, user)
    except Exception:
        db.rollback()
        raise


def _insert_registration(
    db: Session, event_id: int, club_id: int, capacity: int | None, user: CurrentUser
) -> Registration:
    """Lock the seat row, check duplicates and capacity, insert and commit."""
    seats_row = lock_seats(db, event_id, capacity)
    if seats_row.is_closed:
        raise BadRequestError("This event has been cancelled")
    already = db.scalar(
        select(Registration.id).where(
            Registration.event_id == event_id,
            Registration.user_id == user.id,
            Registration.status == RegistrationStatus.CONFIRMED,
        )
    )
    if already is not None:
        raise ConflictError(_DUPLICATE)
    if seats_row.capacity is not None and count_confirmed(db, event_id) >= seats_row.capacity:
        raise BadRequestError("This event is full")

    registration = Registration(
        event_id=event_id, club_id=club_id, user_id=user.id, status=RegistrationStatus.CONFIRMED
    )
    registration.ticket = Ticket(ticket_code=new_ticket_code(), is_valid=True)
    db.add(registration)
    db.commit()  # releases the row lock
    return registration


def list_my_registrations(
    db: Session,
    user: CurrentUser,
    event_id: int | None = None,
    status: RegistrationStatus | None = None,
) -> list[Registration]:
    """The current user's registrations, newest first."""
    query = (
        select(Registration)
        .options(joinedload(Registration.ticket))
        .where(Registration.user_id == user.id)
    )
    if event_id is not None:
        query = query.where(Registration.event_id == event_id)
    if status is not None:
        query = query.where(Registration.status == status)
    return list(db.scalars(query.order_by(Registration.created_at.desc())).all())


def get_own_registration(db: Session, user: CurrentUser, registration_id: int) -> Registration:
    """A registration of the current user (admins may read any). Others get 404."""
    registration = _load(db, registration_id)
    if registration.user_id != user.id and not user.is_admin:
        raise NotFoundError("Registration not found")
    return registration


def cancel_registration(
    db: Session, event_gw: EventGateway, user: CurrentUser, registration_id: int
) -> Registration:
    """A student cancels their own registration before the event starts.

    The seat is released and the ticket stops working immediately.
    """
    registration = _load(db, registration_id)
    if registration.user_id != user.id:
        raise NotFoundError("Registration not found")
    if registration.status == RegistrationStatus.CANCELLED:
        raise ConflictError("This registration is already cancelled")
    event = event_gw.get_event(registration.event_id, user.token)
    if event.start_time <= utcnow():
        raise BadRequestError("The event has already started; the registration can't be cancelled")

    _cancel(registration, CancelReason.STUDENT)
    db.commit()
    return _load(db, registration.id)


def get_ticket(db: Session, user: CurrentUser, registration_id: int) -> TicketOut:
    """The ticket with its QR code. Only its owner (or an admin) can see it."""
    registration = get_own_registration(db, user, registration_id)
    ticket = registration.ticket
    return TicketOut(
        ticket_code=ticket.ticket_code,
        is_valid=ticket.is_valid,
        checked_in_at=ticket.checked_in_at,
        registration_id=registration.id,
        event_id=registration.event_id,
        qr_png_data_uri=qr_png_data_uri(ticket.ticket_code),
    )


def seats(db: Session, event_gw: EventGateway, user: CurrentUser, event_id: int) -> SeatsOut:
    """Capacity, seats taken and seats left for an event the user can see."""
    event = event_gw.get_event(event_id, user.token)
    registered = count_confirmed(db, event_id)
    seats_row = db.get(EventSeats, event_id)
    capacity = seats_row.capacity if seats_row else event.capacity
    left = None if capacity is None else max(capacity - registered, 0)
    return SeatsOut(
        event_id=event_id,
        capacity=capacity,
        registered=registered,
        seats_left=left,
        is_full=left == 0,
    )


# ---------------------------------------------------------------- organisers


def list_attendees(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    user: CurrentUser,
    event_id: int,
    status: RegistrationStatus | None,
) -> list[AttendeeOut]:
    """Organisers of the event's club (and admins) view its registrations with names."""
    event = event_gw.get_event(event_id, user.token)
    if not club_gw.get_access(event.club_id, user.token).can_manage_events:
        raise ForbiddenError("Only the club's organisers can view registrations")

    query = (
        select(Registration)
        .options(joinedload(Registration.ticket))
        .where(Registration.event_id == event_id)
    )
    if status is not None:
        query = query.where(Registration.status == status)
    registrations = db.scalars(query.order_by(Registration.created_at)).all()
    people = club_gw.lookup_users([r.user_id for r in registrations])
    attendees = []
    for r in registrations:
        person = people.get(r.user_id)
        attendees.append(
            AttendeeOut(
                **to_registration_out(r).model_dump(),
                student_name=person.full_name if person else None,
                student_email=person.email if person else None,
                university_id=person.university_id if person else None,
            )
        )
    return attendees


# ---------------------------------------------------------------- internal (Event service)


def cancel_event_registrations(db: Session, event_id: int) -> int:
    """Cascade: the event was cancelled. Close its seats, cancel every confirmed
    registration and invalidate the tickets. Safe to repeat. Returns how many."""
    with process_lock(event_id):
        try:
            seats_row = lock_seats(db, event_id, capacity=0)
            seats_row.is_closed = True
            registrations = db.scalars(
                select(Registration)
                .options(joinedload(Registration.ticket))
                .where(
                    Registration.event_id == event_id,
                    Registration.status == RegistrationStatus.CONFIRMED,
                )
            ).all()
            for registration in registrations:
                _cancel(registration, CancelReason.EVENT_CANCELLED)
            db.commit()
        except Exception:
            db.rollback()
            raise
    return len(registrations)


def set_capacity(db: Session, event_id: int, capacity: int | None) -> int:
    """Set the event's seat limit; 409 if more students are already registered.

    Called by the Event service for every capacity change (before it saves its own
    copy), under the same row lock as registrations, so no registration can slip
    in between the check and the change. Returns the number registered.
    """
    with process_lock(event_id):
        try:
            seats_row = lock_seats(db, event_id, capacity)
            registered = count_confirmed(db, event_id)
            if capacity is not None and registered > capacity:
                raise ConflictError(
                    f"{registered} students are already registered, so capacity can't be "
                    f"lower than {registered}"
                )
            seats_row.capacity = capacity
            db.commit()
        except Exception:
            db.rollback()
            raise
    return registered


def event_registrants(db: Session, event_id: int) -> list[Registration]:
    """Confirmed registrations of an event that still have a valid ticket."""
    return list(
        db.scalars(
            select(Registration)
            .join(Ticket, Ticket.registration_id == Registration.id)
            .options(joinedload(Registration.ticket))
            .where(
                Registration.event_id == event_id,
                Registration.status == RegistrationStatus.CONFIRMED,
                Ticket.is_valid.is_(True),
            )
            .order_by(Registration.id)
        ).all()
    )


def check_in_ticket(db: Session, ticket_code: str, event_id: int) -> TicketCheckOut:
    """Validate a ticket for an event and mark it checked in, exactly once.

    The final step is a single conditional UPDATE (``WHERE checked_in_at IS NULL
    AND is_valid``), so if two scanners submit the same ticket at the same moment
    only one of them is accepted; the other gets ``already_checked_in``.
    """
    code = normalize_ticket_code(ticket_code)
    ticket = db.scalar(
        select(Ticket).options(joinedload(Ticket.registration)).where(Ticket.ticket_code == code)
    )
    if ticket is None:
        return TicketCheckOut(
            result=TicketCheckResult.NOT_FOUND,
            message="Ticket not found. Check the code and try again.",
            ticket_code=code,
        )
    registration = ticket.registration
    if registration.event_id != event_id:
        return TicketCheckOut(
            result=TicketCheckResult.WRONG_EVENT,
            message="This ticket is for a different event.",
            ticket_code=code,
        )

    def outcome(result: TicketCheckResult, message: str) -> TicketCheckOut:
        return TicketCheckOut(
            result=result,
            message=message,
            ticket_code=code,
            registration_id=registration.id,
            user_id=registration.user_id,
            checked_in_at=ticket.checked_in_at,
        )

    if registration.status == RegistrationStatus.CANCELLED or not ticket.is_valid:
        why = (
            "the event was cancelled"
            if registration.cancel_reason == CancelReason.EVENT_CANCELLED
            else "the registration was cancelled"
        )
        return outcome(TicketCheckResult.CANCELLED, f"This ticket is no longer valid: {why}.")
    if ticket.checked_in_at is not None:
        return outcome(TicketCheckResult.ALREADY_CHECKED_IN, "This ticket has already been used.")

    marked = db.execute(
        update(Ticket)
        .where(Ticket.id == ticket.id, Ticket.checked_in_at.is_(None), Ticket.is_valid.is_(True))
        .values(checked_in_at=utcnow())
    )
    db.commit()
    db.refresh(ticket)
    db.refresh(registration)
    if marked.rowcount == 1:
        return outcome(TicketCheckResult.ACCEPTED, "Checked in.")
    if ticket.checked_in_at is not None:  # another scanner was a moment faster
        return outcome(TicketCheckResult.ALREADY_CHECKED_IN, "This ticket has already been used.")
    return outcome(TicketCheckResult.CANCELLED, "This ticket is no longer valid.")
