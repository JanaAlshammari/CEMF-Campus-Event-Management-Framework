"""Event business rules: creation, visibility, editing, publishing, cancellation, bookings.

Club permissions come from the Club & Membership service; resources are booked
through the Resource & Equipment service. This service never touches their tables.
"""

import logging
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from services.event_service.models import Event, EventMode, EventStatus
from services.event_service.schemas.events import (
    DEFAULT_BUFFER,
    MAX_BUFFER,
    BookingInfo,
    ClubBookingOut,
    EventBookingCreate,
    EventCreate,
    EventOut,
    MeetingLinkOut,
    EventUpdate,
)
from services.event_service.services.gateways import (
    ClubGateway,
    RegistrationGateway,
    ResourceGateway,
)
from shared.auth import PRESIDENT_ROLES, CurrentUser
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

NOT_ORGANISER = (
    "Only the club's President, Vice President or Committee Leaders can manage its events"
)


def to_event_out(event: Event) -> EventOut:
    """Convert an Event to its response schema (never the meeting link itself)."""
    columns = {c.name: getattr(event, c.name) for c in Event.__table__.columns}
    columns.pop("meeting_url", None)
    return EventOut.model_validate(
        {
            **columns,
            "has_ended": event.end_time <= utcnow(),
            "has_meeting_link": bool(event.meeting_url),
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
    volunteer: bool | None = None,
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
    if volunteer is not None:
        query = query.where(
            Event.volunteer_hours.is_not(None) if volunteer else Event.volunteer_hours.is_(None)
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


def update_event(
    db: Session,
    club_gw: ClubGateway,
    resource_gw: ResourceGateway,
    registration_gw: RegistrationGateway,
    user: CurrentUser,
    event_id: int,
    data: EventUpdate,
) -> Event:
    """Edit an event. If any step fails, the event (and other services) are left as they were.

    * Capacity changes go to the Registration service first, which enforces seats
      under its own lock and refuses a capacity below the number already registered
      (409). Only then is the event's own copy saved.
    * A time change moves all resource bookings with it, each keeping its setup and
      clean-up time (all-or-nothing, 409 if a resource is taken at the new time).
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
    new_capacity = data.capacity if "capacity" in data.model_fields_set else old_capacity
    capacity_changed = new_capacity != old_capacity
    if capacity_changed:
        registration_gw.set_capacity(event.id, new_capacity)  # 409 -> nothing changed yet

    rescheduled = False
    try:
        for field in ("title", "description", "location"):
            value = getattr(data, field)
            if value is not None:
                setattr(event, field, value)
        event.capacity = new_capacity
        if "volunteer_hours" in data.model_fields_set:
            event.volunteer_hours = data.volunteer_hours
        if data.mode is not None:
            event.mode = data.mode
        if "meeting_url" in data.model_fields_set:
            event.meeting_url = data.meeting_url
        if event.mode == EventMode.IN_PERSON:
            event.meeting_url = None
        elif not event.meeting_url:
            raise BadRequestError(
                "Online events need a meeting link", reason="meeting_url_required"
            )
        event.start_time, event.end_time = new_start, new_end
        if time_changed:
            resource_gw.reschedule(event.id, new_start, new_end, old_start, old_end)
            rescheduled = True
        db.commit()
    except Exception:
        db.rollback()
        # compensate the changes already made in other services
        if rescheduled:
            try:
                resource_gw.reschedule(event.id, old_start, old_end, new_start, new_end)
            except AppError:
                logger.exception("Could not restore bookings of event %s", event.id)
        if capacity_changed:
            try:
                registration_gw.set_capacity(event.id, old_capacity)
            except AppError:
                logger.exception("Could not restore the seat limit of event %s", event.id)
        raise
    db.refresh(event)
    return event


def meeting_link(
    db: Session,
    club_gw: ClubGateway,
    registration_gw: RegistrationGateway,
    user: CurrentUser,
    event_id: int,
) -> MeetingLinkOut:
    """An online event's meeting link: for the club's organisers, admins and students
    with a confirmed registration (`403 not_registered` for others)."""
    event = get_visible_event(db, club_gw, user, event_id)
    if event.mode != EventMode.ONLINE or not event.meeting_url:
        raise NotFoundError("This event has no meeting link", reason="no_meeting_link")
    if event.status == EventStatus.CANCELLED:
        raise ConflictError("This event has been cancelled", reason="event_cancelled")
    if not can_organise(club_gw, user, event.club_id) and not registration_gw.is_registered(
        event.id, user.id
    ):
        raise ForbiddenError(
            "Register for this event to get its meeting link", reason="not_registered"
        )
    return MeetingLinkOut(event_id=event.id, meeting_url=event.meeting_url)


def lookup_events(db: Session, event_ids: list[int]) -> list[Event]:
    """Events by id, any status (internal: other services' records point at them)."""
    if not event_ids:
        return []
    return list(db.scalars(select(Event).where(Event.id.in_(set(event_ids)))).all())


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


def notify_published(club_gw: ClubGateway, event: EventOut, publisher_id: int) -> None:
    """Notify the club's members and fans about a published event (background task).

    Best effort: if the Club service can't be reached, the event stays published and
    the failure is logged.
    """
    try:
        club_gw.notify_event_published(
            event.club_id, event.id, event.title, event.start_time, event.location, publisher_id
        )
    except AppError:
        logger.exception("Could not send notifications for published event %s", event.id)


def delete_draft(
    db: Session,
    club_gw: ClubGateway,
    resource_gw: ResourceGateway,
    user: CurrentUser,
    event_id: int,
) -> None:
    """Delete a draft the user no longer wants. Only its creator may, and only while
    they are the club's President or Vice President (not other officers or admins).

    * someone who can't see the draft -> 404 (drafts aren't revealed)
    * another organiser, or the creator without a President / VP role -> 403
      `not_draft_creator`
    * a published or cancelled event -> 409 `not_draft` (cancel it instead)

    Its venue / equipment requests are released first, so nothing stays reserved for it.
    Drafts can't have registrations, check-ins or feedback, so nothing else refers to it.
    """
    event = get_event(db, event_id)
    access = club_gw.get_access(event.club_id, user.token)
    if event.status == EventStatus.DRAFT and not access.can_manage_events:
        raise NotFoundError("Event not found")
    if event.created_by_user_id != user.id or access.club_role not in PRESIDENT_ROLES:
        raise ForbiddenError(
            "Only the President or Vice President who created this draft can delete it",
            reason="not_draft_creator",
        )
    if event.status != EventStatus.DRAFT:
        raise ConflictError(
            f"Only drafts can be deleted (this event is {event.status}); cancel it instead",
            reason="not_draft",
        )
    resource_gw.cancel_all(event.id)  # 503 if the Resource service is down: nothing deleted
    db.delete(event)
    db.commit()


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


def booking_slot(event: Event, data: EventBookingCreate) -> tuple[datetime, datetime]:
    """The slot to book: setup + event + clean-up (30 minutes each side by default).

    400 `slot_must_cover_event` if the slot doesn't cover the whole event, and
    400 `buffer_too_long` for more than 6 hours of setup or clean-up.
    """
    start = data.start_time or event.start_time - DEFAULT_BUFFER
    end = data.end_time or event.end_time + DEFAULT_BUFFER
    if data.start_time is None and start <= utcnow():
        start = max(event.start_time, utcnow())  # too late for the default setup time
    if start > event.start_time or end < event.end_time:
        raise BadRequestError(
            "The booked time must cover the whole event: start at or before the event "
            "starts (setup) and end at or after it ends (clean-up)",
            reason="slot_must_cover_event",
        )
    if event.start_time - start > MAX_BUFFER or end - event.end_time > MAX_BUFFER:
        raise BadRequestError(
            "Setup and clean-up can each add at most 6 hours to the event",
            reason="buffer_too_long",
        )
    return start, end


def book_resource(
    db: Session,
    club_gw: ClubGateway,
    resource_gw: ResourceGateway,
    user: CurrentUser,
    event_id: int,
    data: EventBookingCreate,
) -> BookingInfo:
    """Organisers request a venue or equipment for the event's slot (setup + event +
    clean-up). The request waits for an admin's approval; an admin's own request is
    approved at once. 409 if the resource is taken or not enough units are free."""
    event = get_event(db, event_id)
    require_organiser(club_gw, user, event.club_id)
    _ensure_editable(event)
    start, end = booking_slot(event, data)
    return resource_gw.book(
        event,
        data.resource_id,
        user.id,
        data.notes,
        quantity=data.quantity,
        start=start,
        end=end,
        auto_approve=user.is_admin,
    )


def list_club_bookings(
    db: Session,
    club_gw: ClubGateway,
    resource_gw: ResourceGateway,
    user: CurrentUser,
    club_id: int,
) -> list[ClubBookingOut]:
    """Organisers see their club's upcoming bookings and requests with their events."""
    require_organiser(club_gw, user, club_id)
    bookings = resource_gw.list_for_club(club_id)
    ids = {b.event_id for b in bookings}
    events = {e.id: e for e in db.scalars(select(Event).where(Event.id.in_(ids)))} if ids else {}
    out = []
    for b in bookings:
        e = events.get(b.event_id)
        out.append(
            ClubBookingOut(
                **b.model_dump(),
                event_title=e.title if e else None,
                event_start_time=e.start_time if e else None,
                event_end_time=e.end_time if e else None,
                event_status=e.status if e else None,
            )
        )
    return out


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
