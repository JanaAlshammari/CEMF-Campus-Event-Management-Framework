"""Event business rules: creation, visibility, editing, publishing, cancellation, bookings.

Club permissions come from the Club & Membership service; resources are booked
through the Resource & Equipment service. This service never touches their tables.
"""

import logging
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from services.event_service.models import Event, EventStatus
from services.event_service.schemas.events import (
    BookingInfo,
    EventCreate,
    EventOut,
    EventUpdate,
)
from services.event_service.services.gateways import (
    ClubGateway,
    RegistrationGateway,
    ResourceGateway,
)
from shared.auth import CurrentUser
from shared.database import utcnow
from shared.errors import (
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from shared.query import like_pattern
from shared.schemas import ClubAccessInfo

logger = logging.getLogger("cemf.events")

NOT_ORGANISER = "Only the club's President or Committee Leaders can manage its events"


def to_event_out(event: Event) -> EventOut:
    """Convert an Event to its response schema."""
    return EventOut.model_validate(
        {
            **{c.name: getattr(event, c.name) for c in Event.__table__.columns},
            "has_ended": event.end_time <= utcnow(),
        }
    )


# ---------------------------------------------------------------- permissions


def require_organiser(club_gw: ClubGateway, user: CurrentUser, club_id: int) -> ClubAccessInfo:
    """Return the user's club access, or 403 unless they may manage the club's events."""
    access = club_gw.get_access(club_id, user.token)
    if not access.can_manage_events:
        raise ForbiddenError(NOT_ORGANISER)
    return access


def can_organise(club_gw: ClubGateway, user: CurrentUser, club_id: int) -> bool:
    """True if the user may manage the club's events (admins always may)."""
    if user.is_admin:
        return True
    try:
        return club_gw.get_access(club_id, user.token).can_manage_events
    except NotFoundError:
        return False


# ---------------------------------------------------------------- queries


def get_event(db: Session, event_id: int) -> Event:
    """Return an event or raise 404."""
    event = db.get(Event, event_id)
    if event is None:
        raise NotFoundError("Event not found")
    return event


def get_visible_event(db: Session, club_gw: ClubGateway, user: CurrentUser, event_id: int) -> Event:
    """Published and cancelled events are visible to everyone logged in; drafts only to
    the club's organisers and admins (404 for others, so drafts aren't revealed)."""
    event = get_event(db, event_id)
    if event.status == EventStatus.DRAFT and not can_organise(club_gw, user, event.club_id):
        raise NotFoundError("Event not found")
    return event


def list_events(
    db: Session,
    club_gw: ClubGateway,
    user: CurrentUser,
    *,
    q: str | None,
    club_id: int | None,
    start: datetime | None,
    end: datetime | None,
    upcoming: bool,
    include_unpublished: bool,
    limit: int,
    offset: int,
) -> tuple[list[Event], int]:
    """Search events. Students only ever see published events.

    `include_unpublished` (drafts + cancelled) needs an admin, or an organiser
    of the club given in `club_id`.
    """
    query = select(Event)
    if include_unpublished:
        if not user.is_admin:
            if club_id is None:
                raise BadRequestError("include_unpublished requires club_id")
            require_organiser(club_gw, user, club_id)
    else:
        query = query.where(Event.status == EventStatus.PUBLISHED)

    if club_id is not None:
        query = query.where(Event.club_id == club_id)
    if q:
        pattern = like_pattern(q)
        query = query.where(
            or_(
                Event.title.ilike(pattern, escape="\\"),
                Event.description.ilike(pattern, escape="\\"),
                Event.location.ilike(pattern, escape="\\"),
            )
        )
    if upcoming:
        query = query.where(Event.end_time > utcnow())
    if start is not None:
        query = query.where(Event.end_time > start)
    if end is not None:
        query = query.where(Event.start_time < end)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(query.order_by(Event.start_time, Event.id).limit(limit).offset(offset)).all()
    return list(items), total


# ---------------------------------------------------------------- commands


def _ensure_future(start: datetime) -> None:
    """Events can't be scheduled in the past."""
    if start <= utcnow():
        raise BadRequestError("The event must start in the future")


def _ensure_editable(event: Event) -> None:
    """Cancelled or finished events can't be changed."""
    if event.status == EventStatus.CANCELLED:
        raise ConflictError("This event has been cancelled and can no longer be changed")
    if event.end_time <= utcnow():
        raise BadRequestError("This event has already ended and can no longer be changed")


def create_event(db: Session, club_gw: ClubGateway, user: CurrentUser, data: EventCreate) -> Event:
    """An organiser creates a draft event for their club."""
    access = require_organiser(club_gw, user, data.club_id)
    if not access.club_is_active:
        raise BadRequestError("This club is inactive and can't create events")
    _ensure_future(data.start_time)
    event = Event(**data.model_dump(), status=EventStatus.DRAFT, created_by_user_id=user.id)
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def _lower_capacity(
    db: Session, registration_gw: RegistrationGateway, event: Event, capacity: int
) -> None:
    """Lower an event's capacity only if everyone already registered still fits.

    The new value is saved *first*, so registrations made from now on already
    respect it; then the Registration service counts the confirmed seats under
    its per-event lock. If they don't fit, the old capacity is restored (409).
    """
    old_capacity = event.capacity
    event.capacity = capacity
    db.commit()
    try:
        registration_gw.check_capacity(event.id, capacity)
    except AppError:
        event.capacity = old_capacity
        db.commit()
        raise


def update_event(
    db: Session,
    club_gw: ClubGateway,
    resource_gw: ResourceGateway,
    registration_gw: RegistrationGateway,
    user: CurrentUser,
    event_id: int,
    data: EventUpdate,
) -> Event:
    """Edit an event.

    * Lowering the capacity below the number of registered students -> 409.
    * A time change moves all resource bookings with it (all-or-nothing, 409 if a
      resource is taken at the new time).
    If any step fails, the event is left exactly as it was.
    """
    event = get_event(db, event_id)
    require_organiser(club_gw, user, event.club_id)
    _ensure_editable(event)

    old_start, old_end = event.start_time, event.end_time
    new_start = data.start_time or old_start
    new_end = data.end_time or old_end
    if new_end <= new_start:
        raise BadRequestError("end_time must be after start_time")
    time_changed = new_start != old_start or new_end != old_end
    if time_changed:
        _ensure_future(new_start)

    old_capacity = event.capacity
    capacity_lowered = data.capacity is not None and data.capacity < old_capacity
    if capacity_lowered:
        _lower_capacity(db, registration_gw, event, data.capacity)

    try:
        for field in ("title", "description", "location", "capacity"):
            value = getattr(data, field)
            if value is not None:
                setattr(event, field, value)
        event.start_time, event.end_time = new_start, new_end
        if time_changed:
            resource_gw.reschedule(event.id, new_start, new_end)
        try:
            db.commit()
        except Exception:
            db.rollback()
            if time_changed:  # compensate: put the bookings back to the original time
                try:
                    resource_gw.reschedule(event.id, old_start, old_end)
                except AppError:
                    logger.exception("Could not restore bookings of event %s", event.id)
            raise
    except Exception:
        db.rollback()
        if capacity_lowered:  # undo the capacity change that was already saved
            event = get_event(db, event_id)
            event.capacity = old_capacity
            db.commit()
        raise
    db.refresh(event)
    return event


def publish_event(db: Session, club_gw: ClubGateway, user: CurrentUser, event_id: int) -> Event:
    """Make a draft event visible to students."""
    event = get_event(db, event_id)
    require_organiser(club_gw, user, event.club_id)
    if event.status != EventStatus.DRAFT:
        raise ConflictError(f"Only draft events can be published (this one is {event.status})")
    _ensure_future(event.start_time)
    event.status = EventStatus.PUBLISHED
    event.published_at = utcnow()
    db.commit()
    db.refresh(event)
    return event


def cancel_event(
    db: Session,
    club_gw: ClubGateway,
    resource_gw: ResourceGateway,
    registration_gw: RegistrationGateway,
    user: CurrentUser,
    event_id: int,
    reason: str | None,
) -> Event:
    """Cancel an event (organisers of the club, or any admin).

    Cascade order:
    1. release the event's resources (Resource service),
    2. cancel all registrations and invalidate their tickets (Registration service),
    3. mark the event cancelled.
    Steps 1 and 2 are idempotent. If a service is down, the event is not marked
    cancelled (503) and the whole request can simply be retried.
    """
    event = get_event(db, event_id)
    require_organiser(club_gw, user, event.club_id)
    if event.status == EventStatus.CANCELLED:
        raise ConflictError("This event is already cancelled")
    if event.end_time <= utcnow():
        raise BadRequestError("This event has already ended and can't be cancelled")

    resource_gw.cancel_all(event.id)
    registration_gw.cancel_all(event.id)

    event.status = EventStatus.CANCELLED
    event.cancelled_at = utcnow()
    event.cancellation_reason = reason
    db.commit()
    db.refresh(event)
    return event


# ---------------------------------------------------------------- bookings


def list_event_bookings(
    db: Session,
    club_gw: ClubGateway,
    resource_gw: ResourceGateway,
    user: CurrentUser,
    event_id: int,
) -> list[BookingInfo]:
    """Organisers view the resources booked for an event."""
    event = get_event(db, event_id)
    require_organiser(club_gw, user, event.club_id)
    return resource_gw.list_for_event(event.id)


def book_resource(
    db: Session,
    club_gw: ClubGateway,
    resource_gw: ResourceGateway,
    user: CurrentUser,
    event_id: int,
    resource_id: int,
    notes: str | None,
) -> BookingInfo:
    """Organisers book a resource for the event's time window (409 if it's taken)."""
    event = get_event(db, event_id)
    require_organiser(club_gw, user, event.club_id)
    _ensure_editable(event)
    return resource_gw.book(event, resource_id, user.id, notes)


def cancel_resource_booking(
    db: Session,
    club_gw: ClubGateway,
    resource_gw: ResourceGateway,
    user: CurrentUser,
    event_id: int,
    booking_id: int,
) -> BookingInfo:
    """Organisers release one of the event's resources."""
    event = get_event(db, event_id)
    require_organiser(club_gw, user, event.club_id)
    return resource_gw.cancel(event.id, booking_id)
