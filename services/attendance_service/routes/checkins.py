"""Check-in endpoints for organisers: open/close, scan or type a ticket, live counts."""

from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.orm import Session

from services.attendance_service.database import get_db
from services.attendance_service.schemas.attendance import (
    AttendanceOut,
    CheckInOut,
    CheckInRequest,
    CheckInStateOut,
    CheckInSummary,
)
from services.attendance_service.services import checkins as checkin_service
from services.attendance_service.services.certificates import generate_certificate
from services.attendance_service.services.gateways import (
    ClubGateway,
    EventGateway,
    RegistrationGateway,
    get_club_gateway,
    get_event_gateway,
    get_registration_gateway,
)
from shared.auth import CurrentUser, get_current_user

router = APIRouter(prefix="/events/{event_id}", tags=["check-in"])


@router.get("/check-in", response_model=CheckInStateOut)
def check_in_state(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> CheckInStateOut:
    """**Organisers:** whether check-in is open, and when it can be opened."""
    return checkin_service.get_state(db, event_gw, club_gw, user, event_id)


@router.post("/check-in/open", response_model=CheckInStateOut)
def open_check_in(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> CheckInStateOut:
    """**Organisers:** open check-in (from `CHECKIN_OPENS_MINUTES_BEFORE` before the
    start until the event ends). Published events only."""
    return checkin_service.open_check_in(db, event_gw, club_gw, user, event_id)


@router.post("/check-in/close", response_model=CheckInStateOut)
def close_check_in(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> CheckInStateOut:
    """**Organisers:** close check-in."""
    return checkin_service.close_check_in(db, event_gw, club_gw, user, event_id)


@router.post("/check-ins", response_model=CheckInOut, status_code=status.HTTP_201_CREATED)
def check_in(
    event_id: int,
    data: CheckInRequest,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    registration_gw: RegistrationGateway = Depends(get_registration_gateway),
    db: Session = Depends(get_db),
) -> CheckInOut:
    """**Organisers:** check in a ticket from a QR scan (`method: "qr"`) or typed code
    (`method: "manual"`).

    Rejections return `404`/`409` with `{"detail": ..., "reason": ...}` where reason is
    `not_found`, `wrong_event`, `cancelled`, `already_checked_in`, `check_in_closed` or
    `event_cancelled`. If the attendance threshold is met, a certificate is created and
    its PDF is rendered in the background after this response is sent.
    """
    response, certificate_id = checkin_service.check_in(
        db, event_gw, club_gw, registration_gw, user, event_id, data.ticket_code, data.method
    )
    if certificate_id is not None:
        background_tasks.add_task(generate_certificate, certificate_id)
    return response


@router.get("/check-ins", response_model=list[AttendanceOut])
def list_check_ins(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> list[AttendanceOut]:
    """**Organisers:** everyone checked in so far (newest first)."""
    return checkin_service.list_attendance(db, event_gw, club_gw, user, event_id)


@router.get("/check-ins/summary", response_model=CheckInSummary)
def check_in_summary(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    registration_gw: RegistrationGateway = Depends(get_registration_gateway),
    db: Session = Depends(get_db),
) -> CheckInSummary:
    """**Organisers:** live check-in count vs. registrations (poll every few seconds)."""
    return checkin_service.summary(db, event_gw, club_gw, registration_gw, user, event_id)
