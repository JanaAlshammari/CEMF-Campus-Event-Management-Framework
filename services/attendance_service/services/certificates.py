"""PDF certificates: unique ids, rendering with ReportLab, owner-only access.

Rendering runs as a FastAPI background task after the check-in response has been
sent, so producing a PDF never slows down the scanner. If a background render
fails, the certificate is marked `failed` and is rendered on demand the next time
its owner downloads it.

Arabic (and any other non-Latin-1) text is drawn with the bundled Amiri font
(SIL Open Font License, see assets/fonts/OFL-Amiri.txt). ReportLab doesn't shape
Arabic itself, so letters are first joined (arabic-reshaper) and put into
right-to-left display order (python-bidi).
"""

import io
import logging
import re
import secrets
from datetime import datetime
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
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

_FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
pdfmetrics.registerFont(TTFont("Amiri", str(_FONT_DIR / "Amiri-Regular.ttf")))
pdfmetrics.registerFont(TTFont("Amiri-Bold", str(_FONT_DIR / "Amiri-Bold.ttf")))

_ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")


def prepare_text(text: str, bold: bool = False) -> tuple[str, str]:
    """Return ``(display_text, font_name)`` for drawing `text` on the certificate.

    Plain Latin-1 text keeps Helvetica. Anything else uses Amiri, and Arabic is
    shaped and reordered so it reads correctly right-to-left.
    """
    if all(ord(ch) < 256 for ch in text):
        return text, "Helvetica-Bold" if bold else "Helvetica"
    if _ARABIC.search(text):
        text = get_display(arabic_reshaper.reshape(text))
    return text, "Amiri-Bold" if bold else "Amiri"


def _draw_centred_parts(
    pdf: canvas.Canvas, x: float, y: float, parts: list[str], size: float
) -> None:
    """Draw several text segments on one centred line, each in its own suitable font
    (e.g. "organised by " in Helvetica followed by an Arabic club name in Amiri)."""
    prepared = [prepare_text(part) for part in parts]
    widths = [pdfmetrics.stringWidth(text, font, size) for text, font in prepared]
    cursor = x - sum(widths) / 2
    for (text, font), width in zip(prepared, widths):
        pdf.setFont(font, size)
        pdf.drawString(cursor, y, text)
        cursor += width


def _draw_centred(
    pdf: canvas.Canvas, x: float, y: float, text: str, size: float, bold: bool = False
) -> None:
    """Draw centred text with the right font and Arabic shaping."""
    display, font = prepare_text(text, bold)
    pdf.setFont(font, size)
    pdf.drawCentredString(x, y, display)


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
    _draw_centred(pdf, center, height - 8.3 * cm, certificate.student_name, 28, bold=True)

    pdf.setFillColor(slate)
    pdf.setFont("Helvetica", 15)
    pdf.drawCentredString(center, height - 10.0 * cm, "attended the event")
    pdf.setFillColor(colors.black)
    _draw_centred(pdf, center, height - 11.5 * cm, certificate.event_title, 20, bold=True)
    pdf.setFillColor(slate)
    _draw_centred_parts(
        pdf, center, height - 12.8 * cm, ["organised by ", certificate.club_name], 14
    )
    pdf.setFont("Helvetica", 14)
    pdf.drawCentredString(center, height - 13.6 * cm, f"on {_format_date(certificate.event_start)}")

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
