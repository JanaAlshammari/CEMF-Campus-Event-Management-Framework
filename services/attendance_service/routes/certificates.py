"""Certificate endpoints: students download only their own PDFs; organisers issue and
email certificates after an event."""

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from services.attendance_service.database import get_db
from services.attendance_service.schemas.attendance import (
    CertificateOut,
    CertificateVerification,
    EventCertificatesOut,
    IssueResult,
    TermCertificateAdminOut,
    TermCertificateOut,
    TermPublish,
    TermPublishResult,
)
from services.attendance_service.services import certificates as certificate_service
from services.attendance_service.services import issuance
from services.attendance_service.services import term_certificates as term_service
from services.attendance_service.services.gateways import (
    ClubGateway,
    EventGateway,
    get_club_gateway,
    get_event_gateway,
)
from shared.auth import CurrentUser, get_current_user
from shared.errors import NotFoundError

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


@router.get("/term/me", response_model=list[TermCertificateOut])
def my_term_certificates(
    user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[TermCertificateOut]:
    """Your end-of-term volunteering certificates (newest term first)."""
    return term_service.list_my_term_certificates(db, user)


@router.get("/term/review", response_model=list[TermCertificateAdminOut])
def review_term_certificates(
    club_id: int | None = Query(default=None, description="Your club (admins: omit for all)"),
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> list[TermCertificateAdminOut]:
    """**Club president / vice president (or admin):** end-of-term certificates that
    include the club, drafts (`is_published: false`) and published, to review and publish."""
    return term_service.review_list(db, club_gw, user, club_id)


@router.post("/term/publish", response_model=TermPublishResult)
def publish_term_certificates(
    data: TermPublish,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> TermPublishResult:
    """**Club president / vice president (or admin):** publish reviewed end-of-term
    certificates. Students see them from now on, get the PDF by email and are notified.
    Officers give their `club_id` and may only publish certificates that include it."""
    result, ids = term_service.publish(db, club_gw, user, data)
    if ids:
        background_tasks.add_task(term_service.deliver_published, ids)
    return result


@router.get("/term/{certificate_uid}/preview", response_class=FileResponse)
def preview_term_certificate(
    certificate_uid: str,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> FileResponse:
    """**Reviewers:** the PDF of an end-of-term certificate before it is published (the
    president / vice president of a club on it, or an admin)."""
    path = term_service.preview_file(db, club_gw, user, certificate_uid)
    return FileResponse(
        path, media_type="application/pdf", filename=f"certificate-{certificate_uid.upper()}.pdf"
    )


@router.get("/verify/{certificate_uid}", response_model=CertificateVerification)
def verify_certificate(
    certificate_uid: str, db: Session = Depends(get_db)
) -> CertificateVerification:
    """**Public:** check that a certificate ID (printed on the PDF, also in its QR code) is
    genuine. Shows the student's name, the event or term, the club(s), the college and,
    for volunteering, the hours. `404 certificate_not_found` otherwise."""
    return term_service.verify(db, certificate_uid)


@router.get("/{certificate_uid}/download", response_class=FileResponse)
def download_certificate(
    certificate_uid: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Download your certificate (attendance or end-of-term volunteering) as a PDF.
    Anyone else gets `404`."""
    try:
        path = certificate_service.certificate_file(db, user, certificate_uid)
    except NotFoundError:
        path = term_service.term_certificate_file(db, user, certificate_uid)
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
    """**Organisers / Admin: publish the event's certificates.** After the event has
    ended, finalise attendance and release a PDF certificate to every verified attendee
    (checked in within the attendance threshold): students see it only from now on, get it
    by email at their registered address and are notified.

    Returns at once (202); PDFs are rendered and emailed in the background. Running it
    again only sends what hasn't been sent yet (failed emails are retried).
    """
    result, certificate_ids, published = issuance.issue_certificates(
        db, event_gw, club_gw, user, event_id
    )
    if certificate_ids:
        background_tasks.add_task(issuance.deliver_certificates, certificate_ids)
    if published:
        background_tasks.add_task(issuance.notify_published, published)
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
