"""Certificates of attendance: unique ids, rendering, owner-only access.

Rendering runs as a FastAPI background task after the check-in response has been
sent, so producing a PDF never slows down the scanner. If a background render
fails, the certificate is marked `failed` and is rendered on demand the next time
its owner downloads it.

The layout (A4 portrait, Arabic, navy and gold, with the issuing college and the
club's logo) is in `certificate_design`. The club's college and logo are fetched from
the Club service the first time a PDF is rendered and copied onto the certificate.
End-of-term volunteering certificates are in `term_certificates`.
"""

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.attendance_service.database import db as attendance_db
from services.attendance_service.models import Certificate, CertificateStatus
from services.attendance_service.schemas.attendance import CertificateOut
from services.attendance_service.services import certificate_design as design
from services.attendance_service.services.certificate_design import (  # noqa: F401 (re-exported)
    NAME_SIZE,
    TEMPLATE_VERSION,
    TEXT_MAX_WIDTH,
    ClubMark,
    _fitted_size,
)
from shared.auth import CurrentUser
from shared.clients import ClubEmblem, get_club_gateway
from shared.config import API_PREFIX
from shared.database import utcnow
from shared.errors import AppError, NotFoundError
from shared.storage import resolve_path, save_bytes

logger = logging.getLogger("cemf.certificates")

_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def prepare_text(text: str, bold: bool = False) -> tuple[str, str]:
    """Return ``(display_text, font_name)`` for drawing `text` on the certificate.

    All text uses the certificate typeface (IBM Plex Sans Arabic); Arabic is shaped
    and reordered so it reads correctly right-to-left.
    """
    return design.shape(text), design.font_for(text, bold)


def new_certificate_uid() -> str:
    """Return a unique-looking public id such as ``CEMF-2026-7KQ2-M9XA``."""
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"CEMF-{utcnow().year}-{raw[:4]}-{raw[4:]}"


@dataclass(frozen=True)
class CertificateFields:
    """What is printed on an attendance certificate."""

    student_name: str
    event_title: str
    event_date: datetime
    club_name: str
    certificate_uid: str
    issued_at: datetime
    college_name: str = ""
    college_name_ar: str = ""
    club_logo: bytes | None = None


def render_certificate(fields: CertificateFields) -> bytes:
    """Render an attendance certificate with the standard CEMF layout."""
    return design.render(
        design.CertificateDesign(
            kind="attendance",
            certificate_uid=fields.certificate_uid,
            issued_at=fields.issued_at,
            student_name=fields.student_name,
            clubs=[ClubMark(fields.club_name, fields.club_logo)],
            college_name_ar=fields.college_name_ar,
            college_name=fields.college_name,
            event_title=fields.event_title,
            event_date=fields.event_date,
            verify_url=design.verify_url(fields.certificate_uid),
        )
    )


def format_date(value: datetime) -> str:
    """Readable date for emails, e.g. ``10 December 2026``."""
    value = design.local_time(value)
    return f"{value.day} {value.strftime('%B %Y')}"


def fetch_emblem(club_id: int) -> ClubEmblem | None:
    """The club's college and logo from the Club service (None if it can't be reached:
    the certificate is then printed with the club's name only)."""
    try:
        return get_club_gateway().get_emblem(club_id)
    except AppError:
        logger.warning("Club %s details unavailable for a certificate", club_id)
        return None


def store_logo(emblem: ClubEmblem) -> str | None:
    """Copy a club logo into this service's storage; returns its path."""
    if not emblem.logo_base64:
        return None
    import base64

    suffix = ".jpg" if (emblem.logo_content_type or "").endswith("jpeg") else ".png"
    return save_bytes(base64.b64decode(emblem.logo_base64), "certificate-logos", suffix)


def read_logo(path: str | None) -> bytes | None:
    """A stored logo's bytes (None if missing)."""
    if not path:
        return None
    try:
        return resolve_path(path).read_bytes()
    except (NotFoundError, OSError):
        return None


def fill_club_details(certificate: Certificate) -> None:
    """Copy the organising club's college and logo onto the certificate (once)."""
    if certificate.club_id is None and certificate.attendance is not None:
        certificate.club_id = certificate.attendance.club_id
    if certificate.club_id is None or certificate.college_name or certificate.club_logo_path:
        return
    emblem = fetch_emblem(certificate.club_id)
    if emblem is None:
        return
    certificate.college_name = emblem.college_name
    certificate.college_name_ar = emblem.college_name_ar
    certificate.club_name = emblem.name or certificate.club_name
    certificate.club_logo_path = store_logo(emblem)


def render_pdf(certificate: Certificate) -> bytes:
    """Render a stored certificate with the standard layout."""
    return render_certificate(
        CertificateFields(
            student_name=certificate.student_name,
            event_title=certificate.event_title,
            event_date=certificate.event_start,
            club_name=certificate.club_name,
            certificate_uid=certificate.certificate_uid,
            issued_at=certificate.issued_at or utcnow(),
            college_name=certificate.college_name or "",
            college_name_ar=certificate.college_name_ar or "",
            club_logo=read_logo(certificate.club_logo_path),
        )
    )


def render_and_store(db: Session, certificate: Certificate) -> Certificate:
    """Render the PDF, save it to storage and mark the certificate issued."""
    certificate.issued_at = certificate.issued_at or utcnow()
    fill_club_details(certificate)
    path = save_bytes(render_pdf(certificate), f"certificates/{certificate.event_id}", ".pdf")
    certificate.file_path = path
    certificate.template_version = TEMPLATE_VERSION
    certificate.status = CertificateStatus.ISSUED
    certificate.error = None
    db.commit()
    return certificate


def generate_certificate(certificate_id: int) -> None:
    """Background task: render one pending certificate (uses its own DB session)."""
    with attendance_db.session() as db:
        certificate = db.get(Certificate, certificate_id)
        if certificate is None or certificate.status == CertificateStatus.ISSUED:
            return
        try:
            render_and_store(db, certificate)
        except Exception as exc:  # never crash the worker; the owner can retry by downloading
            db.rollback()
            logger.exception("Certificate %s could not be generated", certificate_id)
            certificate = db.get(Certificate, certificate_id)
            if certificate is not None:
                certificate.status = CertificateStatus.FAILED
                certificate.error = str(exc)[:500]
                db.commit()


def to_certificate_out(certificate: Certificate) -> CertificateOut:
    """Convert a certificate to the owner's response schema."""
    return CertificateOut(
        certificate_uid=certificate.certificate_uid,
        event_id=certificate.event_id,
        event_title=certificate.event_title,
        club_name=certificate.club_name,
        event_start=certificate.event_start,
        status=certificate.status,
        issued_at=certificate.issued_at,
        download_url=f"{API_PREFIX}/certificates/{certificate.certificate_uid}/download",
        college_name=certificate.college_name or "",
        college_name_ar=certificate.college_name_ar or "",
        verify_url=design.verify_url(certificate.certificate_uid),
    )


def list_my_certificates(db: Session, user: CurrentUser) -> list[Certificate]:
    """The current user's published certificates, newest event first."""
    return list(
        db.scalars(
            select(Certificate)
            .where(Certificate.user_id == user.id, Certificate.is_published.is_(True))
            .order_by(Certificate.event_start.desc())
        ).all()
    )


def certificate_file(db: Session, user: CurrentUser, certificate_uid: str) -> Path:
    """Return the PDF path of the user's own published certificate (404 for anyone else,
    and while it isn't published).

    A certificate that is still pending or failed is rendered right now.
    """
    certificate = db.scalar(
        select(Certificate).where(Certificate.certificate_uid == certificate_uid.upper())
    )
    if certificate is None or certificate.user_id != user.id or not certificate.is_published:
        raise NotFoundError("Certificate not found")  # not yours, or not published yet
    if (
        certificate.status != CertificateStatus.ISSUED
        or not certificate.file_path
        or certificate.template_version < TEMPLATE_VERSION  # made with an older layout
    ):
        render_and_store(db, certificate)
    try:
        return resolve_path(certificate.file_path)
    except NotFoundError:  # file was deleted from storage: render it again
        render_and_store(db, certificate)
        return resolve_path(certificate.file_path)
