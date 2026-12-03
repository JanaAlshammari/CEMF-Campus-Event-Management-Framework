"""End-of-term volunteering certificates and public verification.

An admin issues them from Volunteer reports once a term has ended: every student who
checked in to a volunteering event that started in the term gets one certificate per
college whose clubs they volunteered for (the college issues it, like the reference
design), showing the term, the clubs and the total hours. Issuing the same term again
updates the hours and clubs and renders the PDF again; the certificate ID stays.

Issued certificates are drafts: students don't see them until a president or vice
president of one of the clubs on the certificate (or an admin) has reviewed and
published them. Publishing emails the PDF to the student and notifies them.
"""

import logging
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.attendance_service.database import db as attendance_db
from services.attendance_service.models import (
    Certificate,
    CertificateStatus,
    EmailStatus,
    TermCertificate,
)
from services.attendance_service.schemas.attendance import (
    CertificateVerification,
    TermCertificateAdminOut,
    TermCertificateOut,
    TermClub,
    TermIssue,
    TermIssueResult,
    TermOut,
    TermPublish,
    TermPublishResult,
)
from services.attendance_service.services import certificate_design as design
from services.attendance_service.services.certificates import (
    fetch_emblem,
    fill_club_details,
    new_certificate_uid,
    read_logo,
    store_logo,
)
from services.attendance_service.services.volunteering import source_key, volunteer_records
from shared.auth import CurrentUser
from shared.clients import ClubGateway, EventGateway, get_club_gateway
from shared.config import API_PREFIX
from shared.database import utcnow
from shared.errors import AppError, BadRequestError, ForbiddenError, NotFoundError
from shared.mailer import Attachment, OutgoingEmail, send_email
from shared.storage import resolve_path, save_bytes

logger = logging.getLogger("cemf.certificates")


# ---------------------------------------------------------------- issuing


def issue_term_certificates(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    admin: CurrentUser,
    data: TermIssue,
) -> tuple[TermIssueResult, list[int]]:
    """Create or update the term's certificates. Returns the result and the ids of the
    certificates to render in the background. Only for a term that has ended."""
    if data.end_time > utcnow():
        raise BadRequestError(
            "End-of-term certificates can only be issued after the term has ended",
            reason="term_not_ended",
        )
    records = volunteer_records(
        db, event_gw, club_gw, admin.id, start=data.start_time, end=data.end_time
    )
    clubs = club_gw.lookup_clubs([r.club_id for r in records])

    # (student, college) -> club -> hours
    groups: dict[tuple[int, int], dict[int, float]] = defaultdict(lambda: defaultdict(float))
    events: dict[tuple[int, int], set[tuple]] = defaultdict(set)
    names: dict[int, str] = {}
    for r in records:
        info = clubs.get(r.club_id)
        key = (r.user_id, (info.college_id if info else None) or 0)
        groups[key][r.club_id] += r.hours
        events[key].add(source_key(r))
        names[r.user_id] = r.student_name

    created = updated = 0
    touched: list[TermCertificate] = []
    for (user_id, college_key), club_hours in groups.items():
        ordered = sorted(club_hours.items(), key=lambda item: -item[1])
        first = clubs.get(ordered[0][0])
        club_rows = [
            {
                "id": club_id,
                "name": clubs[club_id].name if club_id in clubs else f"Club #{club_id}",
                "hours": hours,
            }
            for club_id, hours in ordered
        ]
        certificate = db.scalar(
            select(TermCertificate).where(
                TermCertificate.user_id == user_id,
                TermCertificate.period_start == data.start_time,
                TermCertificate.period_end == data.end_time,
                TermCertificate.college_key == college_key,
            )
        )
        if certificate is None:
            certificate = TermCertificate(
                certificate_uid=new_certificate_uid(),
                user_id=user_id,
                period_start=data.start_time,
                period_end=data.end_time,
                college_key=college_key,
            )
            db.add(certificate)
            created += 1
        else:
            updated += 1
        certificate.student_name = names[user_id]
        certificate.term_label = data.term_label
        certificate.college_name = first.college_name if first and college_key else ""
        certificate.college_name_ar = first.college_name_ar if first and college_key else ""
        certificate.clubs = club_rows
        certificate.volunteer_hours = sum(club_hours.values())
        certificate.event_count = len(events[(user_id, college_key)])
        certificate.issued_by_user_id = admin.id
        certificate.status = CertificateStatus.PENDING
        certificate.issued_at = utcnow()
        certificate.file_path = None
        certificate.error = None
        touched.append(certificate)
    db.commit()
    result = TermIssueResult(
        created=created,
        updated=updated,
        students=len({c.user_id for c in touched}),
        certificates=[to_admin_out(c) for c in sorted(touched, key=_order)],
    )
    return result, [c.id for c in touched]


def _order(c: TermCertificate) -> tuple:
    return (-c.volunteer_hours, c.student_name.casefold())


# ---------------------------------------------------------------- rendering


def _fill_logos(certificate: TermCertificate) -> None:
    """Copy each club's logo into storage the first time the PDF is rendered."""
    rows = [dict(row) for row in certificate.clubs]
    changed = False
    for row in rows[:4]:
        if "logo_path" in row:
            continue
        emblem = fetch_emblem(row["id"])
        if emblem is None:
            continue  # try again on the next render
        row["logo_path"] = store_logo(emblem)
        row["name"] = emblem.name or row["name"]
        changed = True
    if changed:
        certificate.clubs = rows


def render_term_pdf(certificate: TermCertificate) -> bytes:
    """Render an end-of-term volunteering certificate."""
    return design.render(
        design.CertificateDesign(
            kind="term",
            certificate_uid=certificate.certificate_uid,
            issued_at=certificate.issued_at or utcnow(),
            student_name=certificate.student_name,
            clubs=[
                design.ClubMark(row["name"], read_logo(row.get("logo_path")))
                for row in certificate.clubs
            ],
            college_name_ar=certificate.college_name_ar,
            college_name=certificate.college_name,
            term_label=certificate.term_label,
            volunteer_hours=certificate.volunteer_hours,
            verify_url=design.verify_url(certificate.certificate_uid),
        )
    )


def render_and_store_term(db: Session, certificate: TermCertificate) -> TermCertificate:
    """Render the PDF, store it and mark the certificate issued."""
    certificate.issued_at = certificate.issued_at or utcnow()
    _fill_logos(certificate)
    certificate.file_path = save_bytes(
        render_term_pdf(certificate), f"term-certificates/{certificate.user_id}", ".pdf"
    )
    certificate.template_version = design.TEMPLATE_VERSION
    certificate.status = CertificateStatus.ISSUED
    certificate.error = None
    db.commit()
    return certificate


def generate_term_certificate(certificate_id: int) -> None:
    """Background task: render one term certificate (uses its own DB session)."""
    with attendance_db.session() as db:
        certificate = db.get(TermCertificate, certificate_id)
        if certificate is None or certificate.status == CertificateStatus.ISSUED:
            return
        try:
            render_and_store_term(db, certificate)
        except Exception as exc:  # the owner's download renders it again
            db.rollback()
            logger.exception("Term certificate %s could not be generated", certificate_id)
            certificate = db.get(TermCertificate, certificate_id)
            if certificate is not None:
                certificate.status = CertificateStatus.FAILED
                certificate.error = str(exc)[:500]
                db.commit()


def term_certificate_file(db: Session, user: CurrentUser, certificate_uid: str):
    """The PDF of the user's own term certificate (rendered now if needed); 404 otherwise."""
    certificate = db.scalar(
        select(TermCertificate).where(TermCertificate.certificate_uid == certificate_uid.upper())
    )
    if certificate is None or certificate.user_id != user.id or not certificate.is_published:
        raise NotFoundError("Certificate not found")  # not yours, or not published yet
    return _pdf_path(db, certificate)


def _pdf_path(db: Session, certificate: TermCertificate):
    """The stored PDF, rendered now if it is missing or made with an older layout."""
    if (
        certificate.status != CertificateStatus.ISSUED
        or not certificate.file_path
        or certificate.template_version < design.TEMPLATE_VERSION
    ):
        render_and_store_term(db, certificate)
    try:
        return resolve_path(certificate.file_path)
    except NotFoundError:
        render_and_store_term(db, certificate)
        return resolve_path(certificate.file_path)


# ---------------------------------------------------------------- listing


def to_out(certificate: TermCertificate) -> TermCertificateOut:
    """A term certificate as its owner sees it."""
    return TermCertificateOut(
        certificate_uid=certificate.certificate_uid,
        term_label=certificate.term_label,
        period_start=certificate.period_start,
        period_end=certificate.period_end,
        college_name=certificate.college_name,
        college_name_ar=certificate.college_name_ar,
        clubs=[TermClub(id=c["id"], name=c["name"], hours=c["hours"]) for c in certificate.clubs],
        volunteer_hours=certificate.volunteer_hours,
        event_count=certificate.event_count,
        status=certificate.status,
        issued_at=certificate.issued_at,
        download_url=f"{API_PREFIX}/certificates/{certificate.certificate_uid}/download",
        verify_url=design.verify_url(certificate.certificate_uid),
    )


def to_admin_out(certificate: TermCertificate) -> TermCertificateAdminOut:
    """A term certificate in the admin's list (with the student)."""
    return TermCertificateAdminOut(
        **to_out(certificate).model_dump(),
        user_id=certificate.user_id,
        student_name=certificate.student_name,
        is_published=certificate.is_published,
        published_at=certificate.published_at,
        email_status=certificate.email_status,
        preview_url=f"{API_PREFIX}/certificates/term/{certificate.certificate_uid}/preview",
    )


def list_my_term_certificates(db: Session, user: CurrentUser) -> list[TermCertificateOut]:
    """The student's published end-of-term certificates, newest term first."""
    rows = db.scalars(
        select(TermCertificate)
        .where(TermCertificate.user_id == user.id, TermCertificate.is_published.is_(True))
        .order_by(TermCertificate.period_end.desc(), TermCertificate.college_name)
    ).all()
    return [to_out(c) for c in rows]


def list_term_certificates(db: Session, start=None, end=None) -> list[TermCertificateAdminOut]:
    """Admin: issued term certificates, for one term (exact period) or all."""
    query = select(TermCertificate)
    if start is not None:
        query = query.where(TermCertificate.period_start == start)
    if end is not None:
        query = query.where(TermCertificate.period_end == end)
    rows = db.scalars(query.order_by(TermCertificate.period_end.desc())).all()
    return [to_admin_out(c) for c in sorted(rows, key=_order)]


def list_terms(db: Session) -> list[TermOut]:
    """Admin: every term certificates were prepared for (label + exact period), newest
    first."""
    terms: dict[tuple, TermOut] = {}
    for c in db.scalars(select(TermCertificate)).all():
        key = (c.period_start, c.period_end)
        term = terms.get(key)
        if term is None:
            term = terms[key] = TermOut(
                term_label=c.term_label,
                start_time=c.period_start,
                end_time=c.period_end,
                certificates=0,
                published=0,
            )
        term.certificates += 1
        term.published += int(c.is_published)
    return sorted(terms.values(), key=lambda t: t.end_time, reverse=True)


# ---------------------------------------------------------------- review & publish


def _includes_club(certificate: TermCertificate, club_id: int) -> bool:
    return any(row["id"] == club_id for row in certificate.clubs)


def _require_reviewer(club_gw: ClubGateway, user: CurrentUser, club_id: int | None) -> None:
    """Admins, or the president / vice president of `club_id`."""
    if user.is_admin:
        return
    if club_id is None:
        raise BadRequestError("Choose your club", reason="club_required")
    if not club_gw.get_access(club_id, user.token).can_manage_club:
        raise ForbiddenError(
            "Only the club's president or vice president can publish its certificates"
        )


def review_list(
    db: Session, club_gw: ClubGateway, user: CurrentUser, club_id: int | None
) -> list[TermCertificateAdminOut]:
    """The end-of-term certificates that include a club (all for admins without a club),
    drafts and published, newest term first."""
    _require_reviewer(club_gw, user, club_id)
    rows = db.scalars(select(TermCertificate).order_by(TermCertificate.period_end.desc())).all()
    if club_id is not None:
        rows = [c for c in rows if _includes_club(c, club_id)]
    return [
        to_admin_out(c) for c in sorted(rows, key=lambda c: (-c.period_end.timestamp(), *_order(c)))
    ]


def preview_file(db: Session, club_gw: ClubGateway, user: CurrentUser, certificate_uid: str):
    """The PDF for a reviewer (an included club's president / vice president, or an admin)
    or for its owner once published."""
    certificate = db.scalar(
        select(TermCertificate).where(TermCertificate.certificate_uid == certificate_uid.upper())
    )
    if certificate is None:
        raise NotFoundError("Certificate not found")
    allowed = user.is_admin or (certificate.user_id == user.id and certificate.is_published)
    if not allowed:
        for row in certificate.clubs:
            try:
                if club_gw.get_access(row["id"], user.token).can_manage_club:
                    allowed = True
                    break
            except AppError:
                continue
    if not allowed:
        raise NotFoundError("Certificate not found")
    return _pdf_path(db, certificate)


def publish(
    db: Session,
    club_gw: ClubGateway,
    user: CurrentUser,
    data: TermPublish,
) -> tuple[TermPublishResult, list[int]]:
    """Publish certificates; returns the result and the ids published now (to email and
    notify in the background)."""
    _require_reviewer(club_gw, user, data.club_id)
    uids = sorted({uid.strip().upper() for uid in data.certificate_uids})
    rows = db.scalars(
        select(TermCertificate).where(TermCertificate.certificate_uid.in_(uids))
    ).all()
    if len(rows) != len(uids):
        raise NotFoundError("Some certificates don't exist", reason="certificate_not_found")
    if data.club_id is not None and not all(_includes_club(c, data.club_id) for c in rows):
        raise ForbiddenError("You can only publish certificates that include your club")
    people = club_gw.lookup_users([c.user_id for c in rows if not c.is_published])
    now = utcnow()
    published: list[int] = []
    for certificate in rows:
        if certificate.is_published:
            continue
        certificate.is_published = True
        certificate.published_at = now
        certificate.published_by_user_id = user.id
        person = people.get(certificate.user_id)
        certificate.recipient_email = person.email if person else None
        published.append(certificate.id)
    db.commit()
    return (
        TermPublishResult(published=len(published), already_published=len(rows) - len(published)),
        published,
    )


def _email_for(certificate: TermCertificate) -> OutgoingEmail:
    clubs = ", ".join(row["name"] for row in certificate.clubs)
    body = (
        f"Dear {certificate.student_name},\n\n"
        f"Thank you for volunteering with {clubs} during {certificate.term_label}: "
        f"{design.hours_text(certificate.volunteer_hours)} volunteer hours.\n\n"
        "Your end-of-term volunteering certificate is attached. You can also download it "
        "at any time from your profile in CEMF (Certificates).\n\n"
        f"Certificate ID: {certificate.certificate_uid}\n"
        f"Verify: {design.verify_url(certificate.certificate_uid)}\n\n"
        "CEMF - Campus Event Management Framework\n"
    )
    pdf = resolve_path(certificate.file_path).read_bytes()
    return OutgoingEmail(
        to=certificate.recipient_email or "",
        subject=f"Your volunteering certificate - {certificate.term_label}",
        body=body,
        attachments=[Attachment(f"certificate-{certificate.certificate_uid}.pdf", pdf)],
    )


def deliver_published(certificate_ids: list[int]) -> None:
    """Background task: email each newly published certificate and notify the student."""
    notices = []
    with attendance_db.session() as db:
        for certificate_id in certificate_ids:
            certificate = db.get(TermCertificate, certificate_id)
            if certificate is None or not certificate.is_published:
                continue
            notices.append(
                {
                    "user_id": certificate.user_id,
                    "title": f"Your volunteering certificate is ready: {certificate.term_label}",
                    "body": f"{design.hours_text(certificate.volunteer_hours)} volunteer hours. "
                    "Open Certificates on your profile.",
                    "link": "/pages/profile.html#certificates",
                    "club_id": certificate.clubs[0]["id"] if certificate.clubs else None,
                }
            )
            if certificate.email_status == EmailStatus.SENT:
                continue
            try:
                if not certificate.recipient_email:
                    raise ValueError("The student's account has no email address")
                _pdf_path(db, certificate)
                send_email(_email_for(certificate))
                certificate.email_status = EmailStatus.SENT
                certificate.emailed_at = utcnow()
                certificate.email_error = None
            except Exception as exc:  # one failure must not stop the others
                db.rollback()
                logger.warning("Term certificate %s not emailed: %s", certificate_id, exc)
                certificate = db.get(TermCertificate, certificate_id)
                certificate.email_status = EmailStatus.FAILED
                certificate.email_error = str(exc)[:500]
            db.commit()
    try:
        get_club_gateway().notify_certificates(notices)
    except AppError:
        logger.warning("Students were not notified about %d certificates", len(notices))


# ---------------------------------------------------------------- verification


def verify(db: Session, certificate_uid: str) -> CertificateVerification:
    """Public check that a certificate ID is genuine (404 if it isn't, or isn't published
    yet)."""
    uid = certificate_uid.strip().upper()
    attendance = db.scalar(
        select(Certificate).where(
            Certificate.certificate_uid == uid, Certificate.is_published.is_(True)
        )
    )
    if attendance is not None:
        if not attendance.college_name:
            fill_club_details(attendance)  # show the college even before the first render
            db.commit()
        return CertificateVerification(
            certificate_uid=uid,
            kind="attendance",
            student_name=attendance.student_name,
            title=attendance.event_title,
            club_names=[attendance.club_name],
            college_name=attendance.college_name or "",
            college_name_ar=attendance.college_name_ar or "",
            event_date=attendance.event_start,
            issued_at=attendance.issued_at,
        )
    term = db.scalar(
        select(TermCertificate).where(
            TermCertificate.certificate_uid == uid, TermCertificate.is_published.is_(True)
        )
    )
    if term is not None:
        return CertificateVerification(
            certificate_uid=uid,
            kind="term",
            student_name=term.student_name,
            title=term.term_label,
            club_names=[c["name"] for c in term.clubs],
            college_name=term.college_name,
            college_name_ar=term.college_name_ar,
            period_start=term.period_start,
            period_end=term.period_end,
            volunteer_hours=term.volunteer_hours,
            issued_at=term.issued_at,
        )
    raise NotFoundError("No certificate has this ID", reason="certificate_not_found")
