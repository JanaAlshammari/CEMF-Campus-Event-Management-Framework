"""Registration endpoints for students (register, tickets, cancel) and organisers."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from services.registration_service.database import get_db
from services.registration_service.models import RegistrationStatus
from services.registration_service.schemas.registrations import (
    AttendeeOut,
    RegistrationCreate,
    RegistrationOut,
    SeatsOut,
    TicketOut,
)
from services.registration_service.services import registrations as registration_service
from services.registration_service.services.gateways import (
    ClubGateway,
    EventGateway,
    get_club_gateway,
    get_event_gateway,
)
from shared.auth import CurrentUser, get_current_user

router = APIRouter(tags=["registrations"])


@router.post("/registrations", response_model=RegistrationOut, status_code=status.HTTP_201_CREATED)
def register(
    data: RegistrationCreate,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    db: Session = Depends(get_db),
) -> RegistrationOut:
    """**Student:** take a seat at a published event and receive a QR ticket.

    `400` if the event is full, cancelled or has started; `409` if already registered.
    """
    registration = registration_service.register(db, event_gw, user, data.event_id)
    return registration_service.to_registration_out(registration)


@router.get("/registrations/me", response_model=list[RegistrationOut])
def my_registrations(
    event_id: int | None = None,
    status_filter: RegistrationStatus | None = None,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RegistrationOut]:
    """Your registrations (optionally for one event, or only confirmed/cancelled)."""
    rows = registration_service.list_my_registrations(db, user, event_id, status_filter)
    return [registration_service.to_registration_out(r) for r in rows]


@router.get("/registrations/{registration_id}", response_model=RegistrationOut)
def get_registration(
    registration_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RegistrationOut:
    """One of your registrations."""
    registration = registration_service.get_own_registration(db, user, registration_id)
    return registration_service.to_registration_out(registration)


@router.post("/registrations/{registration_id}/cancel", response_model=RegistrationOut)
def cancel_registration(
    registration_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    db: Session = Depends(get_db),
) -> RegistrationOut:
    """**Student:** cancel your registration before the event starts.

    The seat is released and the ticket becomes invalid.
    """
    registration = registration_service.cancel_registration(db, event_gw, user, registration_id)
    return registration_service.to_registration_out(registration)


@router.get("/registrations/{registration_id}/ticket", response_model=TicketOut)
def get_ticket(
    registration_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TicketOut:
    """Your ticket, with a QR code (PNG data URI) that encodes only the ticket code."""
    return registration_service.get_ticket(db, user, registration_id)


@router.get("/events/{event_id}/seats", response_model=SeatsOut)
def event_seats(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    db: Session = Depends(get_db),
) -> SeatsOut:
    """Capacity, registered count and seats left for an event."""
    return registration_service.seats(db, event_gw, user, event_id)


@router.get("/events/{event_id}/registrations", response_model=list[AttendeeOut])
def event_registrations(
    event_id: int,
    status_filter: RegistrationStatus | None = None,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> list[AttendeeOut]:
    """**Organisers / Admin:** everyone registered for the event, with names."""
    return registration_service.list_attendees(db, event_gw, club_gw, user, event_id, status_filter)
