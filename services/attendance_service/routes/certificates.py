"""Certificate endpoints: students download only their own PDFs; organisers issue and
email certificates after an event."""

from fastapi import APIRouter, BackgroundTasks, Depends, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from services.attendance_service.database import get_db
from services.attendance_service.schemas.attendance import (
    CertificateOut,
    EventCertificatesOut,
    IssueResult,
)
from services.attendance_service.services import certificates as certificate_service
from services.attendance_service.services import issuance
from services.attendance_service.services.gateways import (
    ClubGateway,
    EventGateway,
    get_club_gateway,
    get_event_gateway,
)
from shared.auth import CurrentUser, get_current_user

router = APIRouter(prefix="/certificates", tags=["certificates"])


@router.get("/me", response_model=list[CertificateOut])
def my_certificates(
    user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[CertificateOut]:
    """Your certificates of attendance."""
    return [
        certificate_service.to_certificate_out(c)
        for c in certificate_service.list_my_certificates(db, user)
    ]


@router.get("/{certificate_uid}/download", response_class=FileResponse)
def download_certificate(
    certificate_uid: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Download your certificate as a PDF. Anyone else gets `404`."""
    path = certificate_service.certificate_file(db, user, certificate_uid)
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"certificate-{certificate_uid.upper()}.pdf",
    )


@router.post(
    "/events/{event_id}/issue",
    response_model=IssueResult,
    status_code=status.HTTP_202_ACCEPTED,
)
def issue_event_certificates(
    event_id: int,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> IssueResult:
    """**Organisers / Admin:** after the event has ended, finalise attendance and email
    a PDF certificate to every verified attendee (checked in within the attendance
    threshold) at their registered address.

    Returns at once (202); PDFs are rendered and emailed in the background. Running it
    again only sends what hasn't been sent yet (failed emails are retried).
    """
    result, certificate_ids = issuance.issue_certificates(db, event_gw, club_gw, user, event_id)
    if certificate_ids:
        background_tasks.add_task(issuance.deliver_certificates, certificate_ids)
    return result


@router.get("/events/{event_id}", response_model=EventCertificatesOut)
def event_certificates(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> EventCertificatesOut:
    """**Organisers / Admin:** certificate and email status of every attendee."""
    return issuance.event_certificates(db, event_gw, club_gw, user, event_id)
