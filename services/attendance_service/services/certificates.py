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
from dataclasses import dataclass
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


def new_certificate_uid() -> str:
    """Return a unique-looking public id such as ``CEMF-2026-7KQ2-M9XA``."""
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"CEMF-{utcnow().year}-{raw[:4]}-{raw[4:]}"


@dataclass(frozen=True)
class CertificateFields:
    """The only parts of a certificate that change. Everything else is the standard
    CEMF template, identical for every club."""

    student_name: str
    event_title: str
    event_date: datetime
    club_name: str
    certificate_uid: str
    issued_at: datetime


# ---- the standard template (one layout for all clubs) -----------------------------
PAGE_WIDTH, PAGE_HEIGHT = landscape(A4)
CENTER_X = PAGE_WIDTH / 2
TEXT_MAX_WIDTH = PAGE_WIDTH - 6 * cm  # dynamic text never runs into the border
BRAND = colors.HexColor("#4338ca")
MUTED = colors.HexColor("#334155")
INK = colors.black
TITLE = "Certificate of Attendance"
LINE_CERTIFY = "This is to certify that"
LINE_ATTENDED = "attended the event"
LINE_ORGANISED = "organised by "
# baseline y and maximum font size of each dynamic field (shrinks to fit the width)
NAME_Y, NAME_SIZE = PAGE_HEIGHT - 8.3 * cm, 28
EVENT_Y, EVENT_SIZE = PAGE_HEIGHT - 11.5 * cm, 20
DATE_Y, DATE_SIZE = PAGE_HEIGHT - 12.6 * cm, 14
CLUB_Y, CLUB_SIZE = PAGE_HEIGHT - 13.6 * cm, 14
MIN_SIZE = 10


def _fitted_size(text: str, font: str, size: float, max_width: float) -> float:
    """Largest font size <= `size` at which `text` fits in `max_width` (min MIN_SIZE)."""
    while size > MIN_SIZE and pdfmetrics.stringWidth(text, font, size) > max_width:
        size -= 0.5
    return size


def _draw_field(pdf: canvas.Canvas, y: float, text: str, size: float, bold: bool = False) -> None:
    """Draw one centred dynamic field, shrinking it if needed (Arabic-aware)."""
    display, font = prepare_text(text, bold)
    pdf.setFont(font, _fitted_size(display, font, size, TEXT_MAX_WIDTH))
    pdf.drawCentredString(CENTER_X, y, display)


def _draw_parts(pdf: canvas.Canvas, y: float, parts: list[str], size: float) -> None:
    """Draw segments on one centred line, each in a suitable font, shrinking together
    (e.g. "organised by " in Helvetica followed by an Arabic club name in Amiri)."""
    prepared = [prepare_text(part) for part in parts]

    def total(at: float) -> float:
        return sum(pdfmetrics.stringWidth(text, font, at) for text, font in prepared)

    while size > MIN_SIZE and total(size) > TEXT_MAX_WIDTH:
        size -= 0.5
    cursor = CENTER_X - total(size) / 2
    for text, font in prepared:
        pdf.setFont(font, size)
        pdf.drawString(cursor, y, text)
        cursor += pdfmetrics.stringWidth(text, font, size)


def render_certificate(fields: CertificateFields) -> bytes:
    """Render the standard CEMF certificate with the given dynamic fields."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(PAGE_WIDTH, PAGE_HEIGHT))
    pdf.setTitle(f"{TITLE} - {fields.certificate_uid}")
    pdf.setAuthor("CEMF - Campus Event Management Framework")

    # fixed frame and headings
    pdf.setStrokeColor(BRAND)
    pdf.setLineWidth(4)
    pdf.rect(1.2 * cm, 1.2 * cm, PAGE_WIDTH - 2.4 * cm, PAGE_HEIGHT - 2.4 * cm)
    pdf.setLineWidth(1)
    pdf.rect(1.6 * cm, 1.6 * cm, PAGE_WIDTH - 3.2 * cm, PAGE_HEIGHT - 3.2 * cm)
    pdf.setFillColor(BRAND)
    pdf.setFont("Helvetica-Bold", 34)
    pdf.drawCentredString(CENTER_X, PAGE_HEIGHT - 4.6 * cm, TITLE)
    pdf.setFillColor(MUTED)
    pdf.setFont("Helvetica", 15)
    pdf.drawCentredString(CENTER_X, PAGE_HEIGHT - 6.6 * cm, LINE_CERTIFY)
    pdf.drawCentredString(CENTER_X, PAGE_HEIGHT - 10.0 * cm, LINE_ATTENDED)

    # dynamic fields: student name, event title & date, club name
    pdf.setFillColor(INK)
    _draw_field(pdf, NAME_Y, fields.student_name, NAME_SIZE, bold=True)
    _draw_field(pdf, EVENT_Y, fields.event_title, EVENT_SIZE, bold=True)
    pdf.setFillColor(MUTED)
    _draw_field(pdf, DATE_Y, f"on {format_date(fields.event_date)}", DATE_SIZE)
    _draw_parts(pdf, CLUB_Y, [LINE_ORGANISED, fields.club_name], CLUB_SIZE)

    # footer: unique id + issue date
    pdf.setFont("Helvetica", 10)
    pdf.drawString(2.4 * cm, 2.4 * cm, f"Certificate ID: {fields.certificate_uid}")
    pdf.drawRightString(PAGE_WIDTH - 2.4 * cm, 2.4 * cm, f"Issued: {format_date(fields.issued_at)}")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def format_date(value: datetime) -> str:
    """Readable date for the certificate, e.g. ``10 December 2026``."""
    return f"{value.day} {value.strftime('%B %Y')}"


def render_pdf(certificate: Certificate) -> bytes:
    """Render a stored certificate with the standard template."""
    return render_certificate(
        CertificateFields(
            student_name=certificate.student_name,
            event_title=certificate.event_title,
            event_date=certificate.event_start,
            club_name=certificate.club_name,
            certificate_uid=certificate.certificate_uid,
            issued_at=certificate.issued_at or utcnow(),
        )
    )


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
