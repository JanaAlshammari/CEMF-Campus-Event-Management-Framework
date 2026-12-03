"""Who can run an event's check-in: the check-in team and self check-in kiosks."""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from services.attendance_service.database import get_db
from services.attendance_service.schemas.attendance import (
    AssignmentOut,
    CheckInAccessOut,
    KioskSessionOut,
    KioskStart,
    KioskStarted,
    StaffAdd,
    StaffOut,
)
from services.attendance_service.services import checkins as checkin_service
from services.attendance_service.services import kiosk as kiosk_service
from services.attendance_service.services import team as team_service
from services.attendance_service.services.gateways import (
    ClubGateway,
    EventGateway,
    get_club_gateway,
    get_event_gateway,
)
from shared.auth import CurrentUser, get_current_user

router = APIRouter(tags=["check-in team & kiosks"])


@router.get("/events/{event_id}/check-in/access", response_model=CheckInAccessOut)
def check_in_access(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> CheckInAccessOut:
    """Whether you can use this event's check-in tool (organiser or check-in team)."""
    return checkin_service.check_in_access(db, event_gw, club_gw, user, event_id)[2]


@router.get("/check-in/assignments/me", response_model=list[AssignmentOut])
def my_assignments(
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    db: Session = Depends(get_db),
) -> list[AssignmentOut]:
    """Upcoming events where you're on the check-in team."""
    return team_service.my_assignments(db, event_gw, user)


@router.get("/events/{event_id}/check-in/team", response_model=list[StaffOut])
def list_team(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> list[StaffOut]:
    """**Organisers and the team:** the event's check-in team."""
    return team_service.list_staff(db, event_gw, club_gw, user, event_id)


@router.post("/events/{event_id}/check-in/team", response_model=list[StaffOut])
def add_to_team(
    event_id: int,
    data: StaffAdd,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> list[StaffOut]:
    """**Organisers:** add accepted club members (e.g. the events committee) to the
    check-in team, so they can check attendees in from their own devices. Returns the
    whole team. Non-members -> `400 not_club_member`."""
    return team_service.add_staff(db, event_gw, club_gw, user, event_id, data.user_ids)


@router.delete("/events/{event_id}/check-in/team/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_from_team(
    event_id: int,
    user_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> Response:
    """**Organisers:** remove someone from the check-in team."""
    team_service.remove_staff(db, event_gw, club_gw, user, event_id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/events/{event_id}/kiosks", response_model=KioskStarted, status_code=status.HTTP_201_CREATED
)
def start_kiosk(
    event_id: int,
    data: KioskStart,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> KioskStarted:
    """**Organisers and the team:** start a self check-in kiosk for the event. The
    response's `token` is shown once; the kiosk device sends it as `X-Kiosk-Token`. It
    works only on `/kiosk` endpoints and stops when the event ends."""
    return kiosk_service.start_kiosk(db, event_gw, club_gw, user, event_id, data)


@router.get("/events/{event_id}/kiosks", response_model=list[KioskSessionOut])
def list_kiosks(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> list[KioskSessionOut]:
    """**Organisers and the team:** the event's active kiosks."""
    return kiosk_service.list_kiosks(db, event_gw, club_gw, user, event_id)


@router.post("/events/{event_id}/kiosks/{kiosk_id}/end", status_code=status.HTTP_204_NO_CONTENT)
def end_kiosk(
    event_id: int,
    kiosk_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> Response:
    """**Organisers and the team:** end a kiosk remotely; its token stops working."""
    kiosk_service.end_kiosk(db, event_gw, club_gw, user, event_id, kiosk_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
