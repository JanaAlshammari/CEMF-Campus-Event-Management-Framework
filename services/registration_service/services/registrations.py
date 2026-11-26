"""Registration rules: seat capacity, one seat per student, tickets, cancellation.

Capacity under concurrency
--------------------------
Every operation that depends on the number of confirmed seats of an event runs
in a transaction that first takes a PostgreSQL *advisory lock* for that event
(``pg_advisory_xact_lock``). Registrations for the same event therefore happen
one at a time: the event's current capacity and status are read from the Event
service *inside* the lock, the seats are counted, and the new registration is
saved before the lock is released at commit. Two students can never both take
the last seat. Registrations for different events don't wait for each other.

The Event service lowers capacity by saving the new value first and then calling
`check_capacity` (same lock). Any registration that read the old capacity has
already committed by the time the check counts, so the check sees it.
"""

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from services.registration_service.models import (
    CancelReason,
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

# First key of the two-part advisory lock, so these locks can't clash with others.
_LOCK_NAMESPACE = 3305
_DUPLICATE = "You are already registered for this event"
_TICKET_CODE_ATTEMPTS = 3


# ---------------------------------------------------------------- helpers


def lock_event(db: Session, event_id: int) -> None:
    """Take the per-event advisory lock until the current transaction ends."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(:namespace, :event_id)"),
        {"namespace": _LOCK_NAMESPACE, "event_id": event_id},
    )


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

    for attempt in range(_TICKET_CODE_ATTEMPTS):
        try:
            lock_event(db, event_id)
            event = event_gw.get_event(event_id, user.token)  # read inside the lock
            if event.status == "cancelled":
                raise BadRequestError("This event has been cancelled")
            if event.status != "published":
                raise BadRequestError("Registration is not open for this event")
            if event.start_time <= utcnow():
                raise BadRequestError("Registration has closed because the event has started")

            already = db.scalar(
                select(Registration.id).where(
                    Registration.event_id == event_id,
                    Registration.user_id == user.id,
                    Registration.status == RegistrationStatus.CONFIRMED,
                )
            )
            if already is not None:
                raise ConflictError(_DUPLICATE)
            if count_confirmed(db, event_id) >= event.capacity:
                raise BadRequestError("This event is full")

            registration = Registration(
                event_id=event_id,
                club_id=event.club_id,
                user_id=user.id,
                status=RegistrationStatus.CONFIRMED,
            )
            registration.ticket = Ticket(ticket_code=new_ticket_code(), is_valid=True)
            db.add(registration)
            db.commit()  # releases the lock
            return _load(db, registration.id)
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
    left = max(event.capacity - registered, 0)
    return SeatsOut(
        event_id=event_id,
        capacity=event.capacity,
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
    """Cascade: the event was cancelled, so cancel every confirmed registration and
    invalidate its ticket. Safe to call repeatedly. Returns how many were cancelled."""
    try:
        lock_event(db, event_id)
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


def check_capacity(db: Session, event_id: int, capacity: int) -> int:
    """Confirm that `capacity` still fits everyone registered (409 otherwise)."""
    try:
        lock_event(db, event_id)
        registered = count_confirmed(db, event_id)
    finally:
        db.rollback()  # read-only: just release the lock
    if registered > capacity:
        raise ConflictError(
            f"{registered} students are already registered, so capacity can't be "
            f"lower than {registered}"
        )
    return registered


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
