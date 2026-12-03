"""Endpoints for the self check-in kiosk device (`X-Kiosk-Token`, no user login)."""

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Response, status
from sqlalchemy.orm import Session

from services.attendance_service.database import get_db
from services.attendance_service.models import KioskSession
from services.attendance_service.schemas.attendance import (
    KioskCheckInOut,
    KioskCheckInRequest,
    KioskInfo,
    KioskMatch,
    KioskSearch,
)
from services.attendance_service.services import kiosk as kiosk_service
from services.attendance_service.services.certificates import generate_certificate
from services.attendance_service.services.gateways import (
    ClubGateway,
    EventGateway,
    RegistrationGateway,
    get_club_gateway,
    get_event_gateway,
    get_registration_gateway,
)

router = APIRouter(prefix="/kiosk", tags=["self check-in kiosk"])


def kiosk_session(
    x_kiosk_token: str | None = Header(default=None, description="From POST /events/{id}/kiosks"),
    db: Session = Depends(get_db),
) -> KioskSession:
    """The kiosk this device runs (401 `kiosk_ended` if the token is missing or ended)."""
    return kiosk_service.session_from_token(db, x_kiosk_token)


@router.get("", response_model=KioskInfo)
def kiosk_info(
    session: KioskSession = Depends(kiosk_session),
    event_gw: EventGateway = Depends(get_event_gateway),
    registration_gw: RegistrationGateway = Depends(get_registration_gateway),
    db: Session = Depends(get_db),
) -> KioskInfo:
    """The event, whether check-in is open, and the live count."""
    return kiosk_service.kiosk_info(db, event_gw, registration_gw, session)


@router.post("/search", response_model=list[KioskMatch])
def kiosk_search(
    data: KioskSearch,
    session: KioskSession = Depends(kiosk_session),
    club_gw: ClubGateway = Depends(get_club_gateway),
    registration_gw: RegistrationGateway = Depends(get_registration_gateway),
    db: Session = Depends(get_db),
) -> list[KioskMatch]:
    """Find yourself by name among the event's registered attendees (at most 6 results,
    first name + last initial and a masked email only)."""
    return kiosk_service.search(db, club_gw, registration_gw, session, data.name)


@router.post("/check-in", response_model=KioskCheckInOut)
def kiosk_check_in(
    data: KioskCheckInRequest,
    background_tasks: BackgroundTasks,
    session: KioskSession = Depends(kiosk_session),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    registration_gw: RegistrationGateway = Depends(get_registration_gateway),
    db: Session = Depends(get_db),
) -> KioskCheckInOut:
    """Check yourself in with your email, university ID or National ID (`identifier`), or
    with a name search result (`registration_id`). Already checked in -> `200` with
    `status: "already_checked_in"`. Not registered -> `404 not_registered`; check-in not
    open -> `409 check_in_closed`. Volunteer hours are credited by the check-in."""
    out, certificate_id = kiosk_service.kiosk_check_in(
        db, event_gw, club_gw, registration_gw, session, data
    )
    if certificate_id is not None:
        background_tasks.add_task(generate_certificate, certificate_id)
    return out


@router.post("/end", status_code=status.HTTP_204_NO_CONTENT)
def end_kiosk(
    session: KioskSession = Depends(kiosk_session), db: Session = Depends(get_db)
) -> Response:
    """End this kiosk (the device needs a new one to check people in again)."""
    kiosk_service.end_own_kiosk(db, session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
