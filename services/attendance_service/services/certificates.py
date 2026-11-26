"""PDF certificates: unique ids, rendering with ReportLab, owner-only access.

Rendering runs as a FastAPI background task after the check-in response has been
sent, so producing a PDF never slows down the scanner. If a background render
fails, the certificate is marked `failed` and is rendered on demand the next time
its owner downloads it.
"""

import io
import logging
import secrets
from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.attendance_service.database import db as attendance_db
from services.attendance_service.models import Certificate, CertificateStatus
from services.attendance_service.schemas.attendance import CertificateOut
from shared.auth import CurrentUser
from shared.config import API_PREFIX
from shared.database import utcnow
from shared.errors import NotFoundError
from shared.storage import resolve_path, save_bytes

logger = logging.getLogger("cemf.certificates")

_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def new_certificate_uid() -> str:
    """Return a unique-looking public id such as ``CEMF-2026-7KQ2-M9XA``."""
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"CEMF-{utcnow().year}-{raw[:4]}-{raw[4:]}"


def _format_date(value: datetime) -> str:
    """Readable date for the certificate, e.g. ``10 December 2026``."""
    return f"{value.day} {value.strftime('%B %Y')}"


def render_pdf(certificate: Certificate) -> bytes:
    """Draw a one-page landscape certificate and return the PDF bytes."""
    buffer = io.BytesIO()
    width, height = landscape(A4)
    pdf = canvas.Canvas(buffer, pagesize=(width, height))
    pdf.setTitle(f"Certificate of Attendance - {certificate.certificate_uid}")
    pdf.setAuthor("CEMF - Campus Event Management Framework")

    indigo = colors.HexColor("#4338ca")
    slate = colors.HexColor("#334155")
    pdf.setStrokeColor(indigo)
    pdf.setLineWidth(4)
    pdf.rect(1.2 * cm, 1.2 * cm, width - 2.4 * cm, height - 2.4 * cm)
    pdf.setLineWidth(1)
    pdf.rect(1.6 * cm, 1.6 * cm, width - 3.2 * cm, height - 3.2 * cm)

    center = width / 2
    pdf.setFillColor(indigo)
    pdf.setFont("Helvetica-Bold", 34)
    pdf.drawCentredString(center, height - 4.6 * cm, "Certificate of Attendance")

    pdf.setFillColor(slate)
    pdf.setFont("Helvetica", 15)
    pdf.drawCentredString(center, height - 6.6 * cm, "This is to certify that")
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 28)
    pdf.drawCentredString(center, height - 8.3 * cm, certificate.student_name)

    pdf.setFillColor(slate)
    pdf.setFont("Helvetica", 15)
    pdf.drawCentredString(center, height - 10.0 * cm, "attended the event")
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 20)
    pdf.drawCentredString(center, height - 11.5 * cm, certificate.event_title)
    pdf.setFillColor(slate)
    pdf.setFont("Helvetica", 14)
    pdf.drawCentredString(
        center,
        height - 12.8 * cm,
        f"organised by {certificate.club_name} on {_format_date(certificate.event_start)}",
    )

    pdf.setFont("Helvetica", 10)
    pdf.drawString(2.4 * cm, 2.4 * cm, f"Certificate ID: {certificate.certificate_uid}")
    issued = certificate.issued_at or utcnow()
    pdf.drawRightString(width - 2.4 * cm, 2.4 * cm, f"Issued: {_format_date(issued)}")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def render_and_store(db: Session, certificate: Certificate) -> Certificate:
    """Render the PDF, save it to storage and mark the certificate issued."""
    certificate.issued_at = certificate.issued_at or utcnow()
    path = save_bytes(render_pdf(certificate), f"certificates/{certificate.event_id}", ".pdf")
    certificate.file_path = path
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
    )


def list_my_certificates(db: Session, user: CurrentUser) -> list[Certificate]:
    """The current user's certificates, newest event first."""
    return list(
        db.scalars(
            select(Certificate)
            .where(Certificate.user_id == user.id)
            .order_by(Certificate.event_start.desc())
        ).all()
    )


def certificate_file(db: Session, user: CurrentUser, certificate_uid: str) -> Path:
    """Return the PDF path of the user's own certificate (404 for anyone else).

    A certificate that is still pending or failed is rendered right now.
    """
    certificate = db.scalar(
        select(Certificate).where(Certificate.certificate_uid == certificate_uid.upper())
    )
    if certificate is None or certificate.user_id != user.id:
        raise NotFoundError("Certificate not found")
    if certificate.status != CertificateStatus.ISSUED or not certificate.file_path:
        render_and_store(db, certificate)
    try:
        return resolve_path(certificate.file_path)
    except NotFoundError:  # file was deleted from storage: render it again
        render_and_store(db, certificate)
        return resolve_path(certificate.file_path)
