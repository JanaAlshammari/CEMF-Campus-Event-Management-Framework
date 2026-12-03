"""Event endpoints: browse/search, organiser management, publishing, cancellation, bookings."""

from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response, status
from sqlalchemy.orm import Session

from services.event_service.database import get_db
from services.event_service.schemas.events import (
    BookingInfo,
    EventBookingCreate,
    EventCancel,
    EventCreate,
    EventOut,
    EventUpdate,
    MeetingLinkOut,
)
from services.event_service.services import events as event_service
from services.event_service.services.gateways import (
    ClubGateway,
    RegistrationGateway,
    ResourceGateway,
    get_club_gateway,
    get_registration_gateway,
    get_resource_gateway,
)
from shared.auth import CurrentUser, get_current_user
from shared.errors import BadRequestError
from shared.schemas import Page

router = APIRouter(prefix="/events", tags=["events"])


def _require_tz(*values: datetime | None) -> None:
    """Query-string times must include a timezone."""
    if any(v is not None and v.tzinfo is None for v in values):
        raise BadRequestError("Times must include a timezone, e.g. 2026-12-01T10:00:00Z")


@router.get("", response_model=Page[EventOut])
def list_events(
    q: str | None = Query(default=None, max_length=100, description="Title, description, place"),
    club_id: int | None = None,
    start_time: datetime | None = Query(default=None, description="Only events ending after"),
    end_time: datetime | None = Query(default=None, description="Only events starting before"),
    upcoming: bool = Query(default=True, description="Hide events that have ended"),
    include_unpublished: bool = Query(
        default=False, description="Drafts + cancelled: admins, or organisers with club_id"
    ),
    volunteer: bool | None = Query(
        default=None, description="true: volunteering events only; false: all other events"
    ),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> Page[EventOut]:
    """Browse and search events. Students see **published** events only."""
    _require_tz(start_time, end_time)
    items, total = event_service.list_events(
        db,
        club_gw,
        user,
        q=q,
        club_id=club_id,
        start=start_time,
        end=end_time,
        upcoming=upcoming,
        include_unpublished=include_unpublished,
        limit=limit,
        offset=offset,
        volunteer=volunteer,
    )
    return Page[EventOut](
        items=[event_service.to_event_out(e) for e in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=EventOut, status_code=status.HTTP_201_CREATED)
def create_event(
    data: EventCreate,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> EventOut:
    """**President / Committee Leader:** create a draft event for your club.

    Rules: all fields required, start in the future, `end_time > start_time`.
    """
    return event_service.to_event_out(event_service.create_event(db, club_gw, user, data))


@router.get("/{event_id}", response_model=EventOut)
def get_event(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> EventOut:
    """View an event. Drafts are visible only to the club's organisers and admins."""
    event = event_service.get_visible_event(db, club_gw, user, event_id)
    return event_service.to_event_out(event)


@router.get("/{event_id}/meeting-link", response_model=MeetingLinkOut)
def get_meeting_link(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    registration_gw: RegistrationGateway = Depends(get_registration_gateway),
    db: Session = Depends(get_db),
) -> MeetingLinkOut:
    """The meeting link of an **online** event, for the club's organisers, admins and
    students registered for it. Others: `403 not_registered`; in-person events: `404`."""
    return event_service.meeting_link(db, club_gw, registration_gw, user, event_id)


@router.patch("/{event_id}", response_model=EventOut)
def update_event(
    event_id: int,
    data: EventUpdate,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    resource_gw: ResourceGateway = Depends(get_resource_gateway),
    registration_gw: RegistrationGateway = Depends(get_registration_gateway),
    db: Session = Depends(get_db),
) -> EventOut:
    """**Organisers:** edit an event.

    Changing its time moves its resource bookings too (`409` if a booked resource
    isn't free at the new time). Capacity can't go below the number of students
    already registered (`409`).
    """
    event = event_service.update_event(
        db, club_gw, resource_gw, registration_gw, user, event_id, data
    )
    return event_service.to_event_out(event)


@router.post("/{event_id}/publish", response_model=EventOut)
def publish_event(
    event_id: int,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> EventOut:
    """**Organisers:** publish a draft so students can see it.

    Afterwards, in the background, the club's members and the students who favorited
    the club get a notification (a failure there never undoes the publish).
    """
    event = event_service.publish_event(db, club_gw, user, event_id)
    out = event_service.to_event_out(event)
    background_tasks.add_task(event_service.notify_published, club_gw, out, user.id)
    return out


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_draft(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    resource_gw: ResourceGateway = Depends(get_resource_gateway),
    db: Session = Depends(get_db),
) -> Response:
    """**The draft's creator (President / Vice President):** delete a draft event.

    Only the user who created the draft, while President or Vice President of its club
    (`403 not_draft_creator` for anyone else). Published or cancelled events can't be
    deleted (`409 not_draft`): cancel them instead. Its venue / equipment requests are
    released.
    """
    event_service.delete_draft(db, club_gw, resource_gw, user, event_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{event_id}/cancel", response_model=EventOut)
def cancel_event(
    event_id: int,
    data: EventCancel,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    resource_gw: ResourceGateway = Depends(get_resource_gateway),
    registration_gw: RegistrationGateway = Depends(get_registration_gateway),
    db: Session = Depends(get_db),
) -> EventOut:
    """**Organisers / Admin:** cancel an event: release its resources, cancel all
    registrations (tickets become invalid), then mark it cancelled."""
    event = event_service.cancel_event(
        db, club_gw, resource_gw, registration_gw, user, event_id, data.reason
    )
    return event_service.to_event_out(event)


@router.get("/{event_id}/bookings", response_model=list[BookingInfo])
def list_event_bookings(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    resource_gw: ResourceGateway = Depends(get_resource_gateway),
    db: Session = Depends(get_db),
) -> list[BookingInfo]:
    """**Organisers:** resources booked for this event."""
    return event_service.list_event_bookings(db, club_gw, resource_gw, user, event_id)


@router.post(
    "/{event_id}/bookings", response_model=BookingInfo, status_code=status.HTTP_201_CREATED
)
def book_resource(
    event_id: int,
    data: EventBookingCreate,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    resource_gw: ResourceGateway = Depends(get_resource_gateway),
    db: Session = Depends(get_db),
) -> BookingInfo:
    """**Organisers:** request a venue or equipment for the event.

    The slot (`start_time`-`end_time`) includes setup before and clean-up after the
    event (default: 30 minutes each side) and must cover the event. Requests are
    `pending` until an admin approves them (an admin's own request is approved at once).
    `409` if the resource is taken or not enough units are free at that time.
    """
    return event_service.book_resource(db, club_gw, resource_gw, user, event_id, data)


@router.post("/{event_id}/bookings/{booking_id}/cancel", response_model=BookingInfo)
def cancel_resource_booking(
    event_id: int,
    booking_id: int,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    resource_gw: ResourceGateway = Depends(get_resource_gateway),
    db: Session = Depends(get_db),
) -> BookingInfo:
    """**Organisers:** release one resource booked for this event."""
    return event_service.cancel_resource_booking(
        db, club_gw, resource_gw, user, event_id, booking_id
    )
