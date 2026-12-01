"""A club's venue and equipment bookings, with the events they are for."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from services.event_service.database import get_db
from services.event_service.schemas.events import ClubBookingOut
from services.event_service.services import events as event_service
from services.event_service.services.gateways import (
    ClubGateway,
    ResourceGateway,
    get_club_gateway,
    get_resource_gateway,
)
from shared.auth import CurrentUser, get_current_user

router = APIRouter(tags=["events"])


@router.get("/clubs/{club_id}/bookings", response_model=list[ClubBookingOut])
def list_club_bookings(
    club_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    club_gw: ClubGateway = Depends(get_club_gateway),
    resource_gw: ResourceGateway = Depends(get_resource_gateway),
) -> list[ClubBookingOut]:
    """**Organisers / Admin:** the club's upcoming venue and equipment bookings and requests
    (pending, approved, rejected, cancelled) with each event's title and time."""
    return event_service.list_club_bookings(db, club_gw, resource_gw, user, club_id)
