"""Post-event certificate issuance and email delivery.

After an event has ended, an organiser finalises attendance. Every verified attendee
(checked in, within the attendance threshold) gets a certificate - created now if it
wasn't already at check-in - and it is emailed as a PDF to the address registered on
their CEMF account.

The request itself only records what has to be done and returns immediately (202).
Rendering and sending run in a background task, one certificate at a time, and each
result is stored (`email_status`: sent / failed + error), so the organiser can watch
progress and safely run the action again: certificates already emailed are skipped,
failed ones are retried.
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from services.attendance_service.database import db as attendance_db
from services.attendance_service.models import (
    Attendance,
    Certificate,
    CertificateStatus,
    EmailStatus,
    EventCheckIn,
)
from services.attendance_service.schemas.attendance import (
    EventCertificateRow,
    EventCertificatesOut,
    IssueResult,
)
from services.attendance_service.services.certificates import (
    format_date,
    new_certificate_uid,
    render_and_store,
    resolve_path,
)
from services.attendance_service.services.checkins import (
    organiser_event,
    qualifies_for_certificate,
)
from services.attendance_service.services.gateways import (
    ClubGateway,
    EventGateway,
    get_club_gateway,
)
from shared.auth import CurrentUser
from shared.database import utcnow
from shared.errors import AppError, BadRequestError, ConflictError
from shared.mailer import Attachment, EmailError, OutgoingEmail, send_email

logger = logging.getLogger("cemf.certificates")


def issue_certificates(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    user: CurrentUser,
    event_id: int,
) -> tuple[IssueResult, list[int]]:
    """Publish the event's certificates: finalise attendance, release a certificate to
    every verified attendee and queue it to be emailed.

    Returns the summary, the ids of the certificates to render and email, and the ids of
    the certificates published now (their students are notified).
    """
    event, access = organiser_event(event_gw, club_gw, user, event_id)
    if event.status != "published":
        raise ConflictError(
            "Certificates can only be issued for a published event", reason="not_published"
        )
    if event.end_time > utcnow():
        raise BadRequestError(
            "Certificates can be issued once the event has ended", reason="event_not_ended"
        )

    attendances = db.scalars(
        select(Attendance)
        .options(joinedload(Attendance.certificate))
        .where(Attendance.event_id == event_id)
        .order_by(Attendance.checked_in_at)
    ).all()
    people = club_gw.lookup_users([a.user_id for a in attendances])

    queued: list[int] = []
    published: list[int] = []
    already_emailed = skipped_late = 0
    now = utcnow()
    for attendance in attendances:
        if not qualifies_for_certificate(event, attendance.checked_in_at):
            skipped_late += 1
            continue
        person = people.get(attendance.user_id)
        certificate = attendance.certificate
        if certificate is None:
            certificate = Certificate(
                certificate_uid=new_certificate_uid(),
                event_id=event_id,
                user_id=attendance.user_id,
                status=CertificateStatus.PENDING,
                student_name=person.full_name if person else f"Student #{attendance.user_id}",
                event_title=event.title,
                club_name=access.club_name,
                event_start=event.start_time,
                event_end=event.end_time,
            )
            attendance.certificate = certificate
        if person is not None:
            certificate.recipient_email = person.email  # current registered address
        if not certificate.is_published:  # publishing releases it to the student
            certificate.is_published = True
            certificate.published_at = now
            certificate.published_by_user_id = user.id
            db.flush()
            published.append(certificate.id)
        if certificate.email_status == EmailStatus.SENT:
            already_emailed += 1
            continue
        db.flush()
        queued.append(certificate.id)

    row = db.get(EventCheckIn, event_id) or EventCheckIn(event_id=event_id, club_id=event.club_id)
    row.is_open = False
    row.closed_at = row.closed_at or utcnow()
    row.finalized_at = utcnow()
    row.finalized_by_user_id = user.id
    db.add(row)
    db.commit()

    result = IssueResult(
        event_id=event_id,
        attendees=len(attendances),
        queued=len(queued),
        already_emailed=already_emailed,
        skipped_late=skipped_late,
        published=len(published),
        finalized_at=row.finalized_at,
    )
    return result, queued, published


def _email_for(certificate: Certificate) -> OutgoingEmail:
    """The certificate email (PDF attached)."""
    body = (
        f"Dear {certificate.student_name},\n\n"
        f'Thank you for attending "{certificate.event_title}", organised by '
        f"{certificate.club_name} on {format_date(certificate.event_start)}.\n\n"
        "Your certificate of attendance is attached to this email. You can also download "
        "it at any time from My tickets in CEMF.\n\n"
        f"Certificate ID: {certificate.certificate_uid}\n\n"
        "CEMF - Campus Event Management Framework\n"
    )
    pdf = resolve_path(certificate.file_path).read_bytes()
    return OutgoingEmail(
        to=certificate.recipient_email or "",
        subject=f"Your certificate of attendance - {certificate.event_title}",
        body=body,
        attachments=[Attachment(f"certificate-{certificate.certificate_uid}.pdf", pdf)],
    )


def notify_published(certificate_ids: list[int]) -> None:
    """Background task: tell each student that their certificate was published."""
    with attendance_db.session() as db:
        items = [
            {
                "user_id": c.user_id,
                "title": f"Your certificate is ready: {c.event_title}",
                "body": f"{c.club_name} published your certificate of attendance.",
                "link": "/pages/profile.html#certificates",
                "club_id": c.attendance.club_id if c.attendance else None,
            }
            for c in db.scalars(select(Certificate).where(Certificate.id.in_(certificate_ids)))
        ]
    try:
        get_club_gateway().notify_certificates(items)
    except AppError:
        logger.warning("Students were not notified about %d certificates", len(items))


def deliver_certificates(certificate_ids: list[int]) -> None:
    """Background task: render (if needed) and email each certificate, recording results."""
    with attendance_db.session() as db:
        for certificate_id in certificate_ids:
            certificate = db.get(Certificate, certificate_id)
            if certificate is None or certificate.email_status == EmailStatus.SENT:
                continue
            try:
                if not certificate.recipient_email:
                    raise EmailError("The student's account has no email address")
                if certificate.status != CertificateStatus.ISSUED or not certificate.file_path:
                    render_and_store(db, certificate)
                send_email(_email_for(certificate))
                certificate.email_status = EmailStatus.SENT
                certificate.emailed_at = utcnow()
                certificate.email_error = None
            except Exception as exc:  # one failure must not stop the others
                db.rollback()
                logger.warning("Certificate %s not emailed: %s", certificate_id, exc)
                certificate = db.get(Certificate, certificate_id)
                certificate.email_status = EmailStatus.FAILED
                certificate.email_error = str(exc)[:500]
            db.commit()


def event_certificates(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    user: CurrentUser,
    event_id: int,
) -> EventCertificatesOut:
    """Organisers: certificate and email status of every attendee of an event."""
    event, _ = organiser_event(event_gw, club_gw, user, event_id)
    attendances = db.scalars(
        select(Attendance)
        .options(joinedload(Attendance.certificate))
        .where(Attendance.event_id == event_id)
        .order_by(Attendance.checked_in_at)
    ).all()
    people = club_gw.lookup_users([a.user_id for a in attendances])
    rows = []
    for attendance in attendances:
        certificate = attendance.certificate
        person = people.get(attendance.user_id)
        rows.append(
            EventCertificateRow(
                user_id=attendance.user_id,
                student_name=person.full_name if person else None,
                email=(
                    certificate.recipient_email
                    if certificate and certificate.recipient_email
                    else person.email if person else None
                ),
                checked_in_at=attendance.checked_in_at,
                eligible=qualifies_for_certificate(event, attendance.checked_in_at),
                certificate_uid=certificate.certificate_uid if certificate else None,
                certificate_status=certificate.status if certificate else None,
                email_status=certificate.email_status if certificate else None,
                emailed_at=certificate.emailed_at if certificate else None,
                email_error=certificate.email_error if certificate else None,
                published=bool(certificate and certificate.is_published),
            )
        )
    finalized = db.get(EventCheckIn, event_id)
    return EventCertificatesOut(
        event_id=event_id,
        event_ended=event.end_time <= utcnow(),
        finalized_at=finalized.finalized_at if finalized else None,
        attendees=len(rows),
        emailed=sum(1 for r in rows if r.email_status == EmailStatus.SENT),
        failed=sum(1 for r in rows if r.email_status == EmailStatus.FAILED),
        published=sum(1 for r in rows if r.published),
        rows=rows,
    )
