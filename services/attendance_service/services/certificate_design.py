"""The CEMF certificate layouts, in CEMF's colours (deep purple #400080, yellow #ffcc00)
and one typeface (IBM Plex Sans Arabic, which also has Latin letters).

* **End-of-term volunteering** (A4 portrait, formal): a lavender header band with the
  club logo(s) and name, a purple strip with the issuing college, the purple-and-yellow
  "شهادة شكر وتقدير" calligraphy emblem as the title between yellow lines, the text with
  the student's name, and a footer with the certificate ID, issue date and a QR code.
* **Attendance** (A4 landscape, light): a thin purple and yellow top rule, the club's
  logo and name, a plain title, the text, and a small footer with the ID and QR code.

There is no signature block: certificates are verified by their ID instead.

ReportLab doesn't shape Arabic, so each line is shaped (arabic-reshaper) and put into
display order (python-bidi, always right to left for Arabic lines) after the paragraph
has been wrapped in logical order.
"""

import io
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path
from typing import Literal

import arabic_reshaper
from bidi.algorithm import get_display
from PIL import Image
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import STATE_DEFAULTS, Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from shared.config import get_settings

logger = logging.getLogger("cemf.certificates")

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_FONT_DIR = _ASSETS / "fonts"
# The certificate typeface (SIL Open Font License, assets/fonts/OFL-IBMPlexSansArabic.txt):
# the same IBM Plex Sans Arabic the CEMF website uses for Arabic.
FONT = "PlexArabic"
FONT_MEDIUM = "PlexArabic-Medium"
FONT_SEMIBOLD = "PlexArabic-SemiBold"
FONT_BOLD = "PlexArabic-Bold"
for _name, _file in (
    (FONT, "IBMPlexSansArabic-Regular.ttf"),
    (FONT_MEDIUM, "IBMPlexSansArabic-Medium.ttf"),
    (FONT_SEMIBOLD, "IBMPlexSansArabic-SemiBold.ttf"),
    (FONT_BOLD, "IBMPlexSansArabic-Bold.ttf"),
):
    if _name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(_name, str(_FONT_DIR / _file)))
CEMF_LOGO = _ASSETS / "cemf-logo.png"
# The "شهادة شكر وتقدير" calligraphy from the cover of the reference certificate, stored
# as its original vector shapes (emblem.json) plus three small gradient pieces.
EMBLEM_DIR = _ASSETS / "emblem"

# Bump when a layout changes: stored PDFs from an older layout are rendered again.
TEMPLATE_VERSION = 5

PAGE_WIDTH, PAGE_HEIGHT = A4  # portrait (end of term)
LAND_WIDTH, LAND_HEIGHT = landscape(A4)  # attendance
CENTER_X = PAGE_WIDTH / 2
TEXT_MAX_WIDTH = PAGE_WIDTH - 4.6 * 28.35  # dynamic text keeps clear of the edges
NAME_SIZE = 27
MIN_SIZE = 10

# CEMF colours (frontend/css/theme.css): brand purple scale and accent yellow
PURPLE = colors.HexColor("#400080")  # brand-600: titles, strip, name
PURPLE_DEEP = colors.HexColor("#2A0055")  # brand-800: body text
PURPLE_MID = colors.HexColor("#7426C2")  # brand-500: secondary lines
LAVENDER = colors.HexColor("#F6F0FC")  # brand-50: header band
LAVENDER_LINE = colors.HexColor("#DBC2F2")  # brand-200: thin rules
YELLOW = colors.HexColor("#FFCC00")  # accent: ornaments, emblem dots
MUTED = colors.HexColor("#6B5B7E")
WHITE = colors.white
# emblem tones: the original light gold becomes purple, the darker gold (the dots) yellow
EMBLEM_TONES = {(0.612, 0.49, 0.2): PURPLE, (0.498, 0.388, 0.176): YELLOW}

ARABIC = re.compile("[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
ARABIC_MONTHS = [
    "يناير",
    "فبراير",
    "مارس",
    "أبريل",
    "مايو",
    "يونيو",
    "يوليو",
    "أغسطس",
    "سبتمبر",
    "أكتوبر",
    "نوفمبر",
    "ديسمبر",
]
CLOSING = "مع تمنياتنا بدوام التميّز والعطاء."


@dataclass(frozen=True)
class ClubMark:
    """A club printed on a certificate: its name and, when it has one, its logo image."""

    name: str
    logo: bytes | None = None


@dataclass
class CertificateDesign:
    """Everything printed on one certificate."""

    kind: Literal["attendance", "term"]
    certificate_uid: str
    issued_at: datetime
    student_name: str
    clubs: list[ClubMark]
    college_name_ar: str = ""
    college_name: str = ""
    # attendance
    event_title: str = ""
    event_date: datetime | None = None
    # end of term
    term_label: str = ""
    volunteer_hours: float = 0
    verify_url: str = field(default="")


# ---------------------------------------------------------------- text helpers


def shape(text: str) -> str:
    """Display form of a line: Arabic letters joined and the line in visual order.

    Any line with Arabic is laid out right to left, even when it starts with an English
    word (e.g. a wrapped line beginning with "Computer Science Club")."""
    if not ARABIC.search(text):
        return text
    return get_display(arabic_reshaper.reshape(text), base_dir="R")


def font_for(text: str = "", bold: bool = False) -> str:
    """The certificate typeface for any text (Arabic or Latin)."""
    return FONT_BOLD if bold else FONT


def _fitted_size(text: str, font: str, size: float, max_width: float) -> float:
    """Largest font size <= `size` at which `text` fits in `max_width` (min MIN_SIZE)."""
    while size > MIN_SIZE and pdfmetrics.stringWidth(text, font, size) > max_width:
        size -= 0.5
    return size


def wrap(text: str, font: str, size: float, max_width: float) -> list[str]:
    """Wrap a logical-order paragraph into lines that fit, then shape each line."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and pdfmetrics.stringWidth(shape(candidate), font, size) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return [shape(line) for line in lines]


def local_time(value: datetime) -> datetime:
    """The time on the campus clock (CERTIFICATE_UTC_OFFSET_HOURS, Saudi Arabia: +3)."""
    offset = timedelta(hours=get_settings().certificate_utc_offset_hours)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone(offset))


def arabic_date(value: datetime) -> str:
    """e.g. "10 ديسمبر 2026"."""
    value = local_time(value)
    return f"{value.day} {ARABIC_MONTHS[value.month - 1]} {value.year}"


def hours_text(hours: float) -> str:
    """19 -> "19", 7.5 -> "7.5"."""
    return f"{hours:g}"


# ---------------------------------------------------------------- drawing helpers


def _centered(
    pdf: canvas.Canvas,
    x: float,
    y: float,
    text: str,
    size: float,
    color,
    font: str = FONT,
    max_width: float = TEXT_MAX_WIDTH,
) -> None:
    display = shape(text)
    pdf.setFont(font, _fitted_size(display, font, size, max_width))
    pdf.setFillColor(color)
    pdf.drawCentredString(x, y, display)


def _paragraph(
    pdf: canvas.Canvas,
    x: float,
    y: float,
    text: str,
    size: float,
    color,
    width: float,
    leading: float,
) -> float:
    """A centred, wrapped paragraph; returns the y below it."""
    pdf.setFillColor(color)
    for line in wrap(text, FONT, size, width):
        pdf.setFont(FONT, size)
        pdf.drawCentredString(x, y, line)
        y -= leading
    return y


def _image(pdf: canvas.Canvas, data: bytes | Path, x: float, y: float, w: float, h: float) -> bool:
    """Draw an image scaled into the box; False if it can't be read."""
    try:
        reader = ImageReader(str(data) if isinstance(data, Path) else io.BytesIO(data))
        pdf.drawImage(reader, x, y, w, h, preserveAspectRatio=True, anchor="c", mask="auto")
        return True
    except Exception:  # a broken logo never stops a certificate
        logger.warning("Could not draw an image on a certificate", exc_info=True)
        return False


def _qr(pdf: canvas.Canvas, url: str, x: float, y: float, size: float) -> None:
    widget = QrCodeWidget(url, barLevel="M")
    x0, y0, x1, y1 = widget.getBounds()
    drawing = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    drawing.add(widget)
    # the graphics renderer selects a default font (Times-Roman) even for a QR code;
    # keep the certificate to its one typeface
    previous = STATE_DEFAULTS["fontName"]
    STATE_DEFAULTS["fontName"] = FONT
    try:
        renderPDF.draw(drawing, pdf, x, y)
    finally:
        STATE_DEFAULTS["fontName"] = previous


# ---------------------------------------------------------------- emblem


@cache
def _emblem_spec() -> dict | None:
    """The emblem's shapes (None if the asset is missing: the text title is used)."""
    try:
        return json.loads((EMBLEM_DIR / "emblem.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Certificate emblem asset missing; using the text title")
        return None


@cache
def _tinted_piece(file: str) -> bytes:
    """A gradient piece of the emblem recoloured CEMF yellow (its shape is kept)."""
    with Image.open(EMBLEM_DIR / file) as original:
        alpha = original.convert("RGBA").getchannel("A")
    tinted = Image.new("RGBA", alpha.size, (255, 204, 0, 255))
    tinted.putalpha(alpha)
    buffer = io.BytesIO()
    tinted.save(buffer, format="PNG")
    return buffer.getvalue()


def emblem_width(height: float) -> float:
    """Width of the emblem drawn `height` points tall (0 if it isn't available)."""
    spec = _emblem_spec()
    return spec["width"] * height / spec["height"] if spec else 0


def draw_emblem(pdf: canvas.Canvas, x: float, y: float, height: float) -> bool:
    """Draw the calligraphy emblem (CEMF purple, yellow dots) with its lower-left corner
    at (x, y)."""
    spec = _emblem_spec()
    if spec is None:
        return False
    scale = height / spec["height"]
    pdf.saveState()
    pdf.translate(x, y)
    pdf.scale(scale, scale)
    for shape_ in spec["fills"]:
        pdf.setFillColor(EMBLEM_TONES.get(tuple(shape_["color"]), PURPLE))
        path = pdf.beginPath()
        for sub in shape_["subpaths"]:
            path.moveTo(*sub[0])
            for point in sub[1:]:
                path.lineTo(*point)
            path.close()
        pdf.drawPath(path, stroke=0, fill=1, fillMode=0)  # even-odd, like the original
    for piece in spec["images"]:
        reader = ImageReader(io.BytesIO(_tinted_piece(piece["file"])))
        pdf.drawImage(reader, piece["x"], piece["y"], piece["w"], piece["h"], mask="auto")
    pdf.restoreState()
    return True


# ---------------------------------------------------------------- shared wording


def _issuer(design: CertificateDesign) -> str:
    """The issuing college (or the club when it has none)."""
    if design.college_name_ar or design.college_name:
        return design.college_name_ar or design.college_name
    if design.clubs:
        return design.clubs[0].name
    return "منصة CEMF"


def _term_text(design: CertificateDesign) -> str:
    names = [c.name for c in design.clubs]
    if len(names) == 1:
        clubs = names[0]
    elif design.college_name_ar or design.college_name:
        clubs = f"أندية الكلية ({'، '.join(names)})"
    else:
        clubs = "، ".join(names)
    return (
        f"وذلك تقديرًا للمساهمة الفعّالة والجهود المبذولة في دعم أنشطة وفعاليات {clubs} "
        f"خلال {design.term_label}، بتقديم ({hours_text(design.volunteer_hours)}) ساعة تطوعية."
    )


def _attendance_text(design: CertificateDesign) -> str:
    club = design.clubs[0].name if design.clubs else ""
    when = f" بتاريخ {arabic_date(design.event_date)}" if design.event_date else ""
    return f'فعالية "{design.event_title}" التي نظّمها {club}{when}.'


def _verification_lines(
    pdf: canvas.Canvas, design: CertificateDesign, right: float, y: float, size: float = 10
) -> None:
    """Certificate ID, issue date and the verification link, right-aligned."""
    rows = [
        (f"رقم الشهادة: {design.certificate_uid}", size, PURPLE_DEEP),
        (f"تاريخ الإصدار: {arabic_date(design.issued_at)}", size, PURPLE_DEEP),
        ("للتحقق من الشهادة امسح الرمز أو افتح الرابط:", size - 1, MUTED),
    ]
    for text, s, color in rows:
        pdf.setFont(FONT, s)
        pdf.setFillColor(color)
        pdf.drawRightString(right, y, shape(text))
        y -= s + 5
    if design.verify_url:
        pdf.setFont(FONT, size - 2.5)
        pdf.setFillColor(MUTED)
        pdf.drawRightString(right, y + 2, design.verify_url)


# ---------------------------------------------------------------- end of term (portrait)


def _ornament(pdf: canvas.Canvas, y: float, inner: float, outer: float, mirror: bool) -> None:
    """Thin yellow line with two parallelograms, like the reference design."""
    sign = -1 if mirror else 1

    def X(v: float) -> float:
        return CENTER_X + sign * v

    pdf.setStrokeColor(YELLOW)
    pdf.setLineWidth(1)
    pdf.line(X(inner), y, X(outer), y)
    for start in (outer - 95, outer - 45):
        pts = [(start, y), (start + 22, y + 13), (start + 52, y + 13), (start + 30, y)]
        path = pdf.beginPath()
        path.moveTo(X(pts[0][0]), pts[0][1])
        for px, py in pts[1:]:
            path.lineTo(X(px), py)
        path.close()
        pdf.drawPath(path, stroke=1, fill=0)


def _term_header(pdf: canvas.Canvas, design: CertificateDesign) -> None:
    band_bottom = PAGE_HEIGHT - 150
    pdf.setFillColor(LAVENDER)
    pdf.rect(0, band_bottom, PAGE_WIDTH, 150, stroke=0, fill=1)
    if CEMF_LOGO.exists():  # small platform mark in the corner
        _image(pdf, CEMF_LOGO, 26, PAGE_HEIGHT - 44, 70, 22)

    clubs = design.clubs[:4]
    logos = [c for c in clubs if c.logo]
    names = " · ".join(c.name for c in clubs) or "CEMF"
    if logos:
        size, gap = 66, 18
        total = len(logos) * size + (len(logos) - 1) * gap
        x = CENTER_X - total / 2
        for club in logos:
            _image(pdf, club.logo, x, PAGE_HEIGHT - 30 - size, size, size)
            x += size + gap
        _centered(pdf, CENTER_X, band_bottom + 20, names, 15, PURPLE, FONT_SEMIBOLD)
    else:  # no logo: the club name is the emblem
        _centered(pdf, CENTER_X, band_bottom + 58, names, 24, PURPLE, FONT_BOLD)

    # purple strip with the issuing college, on a thin yellow rule
    pdf.setFillColor(PURPLE)
    pdf.rect(0, band_bottom - 24, PAGE_WIDTH, 24, stroke=0, fill=1)
    pdf.setFillColor(YELLOW)
    pdf.rect(0, band_bottom - 27, PAGE_WIDTH, 3, stroke=0, fill=1)
    college = " · ".join(n for n in (design.college_name_ar, design.college_name) if n)
    _centered(
        pdf,
        CENTER_X,
        band_bottom - 16,
        college or "CEMF · Campus Event Management Framework",
        10,
        WHITE,
        FONT_MEDIUM,
        max_width=PAGE_WIDTH - 60,
    )


def _term_title(pdf: canvas.Canvas) -> float:
    subtitle = "شهادة العمل التطوعي لنهاية الفصل · End-of-Term Volunteering"
    if _emblem_spec() is not None:
        height = 74
        width = emblem_width(height)
        bottom = PAGE_HEIGHT - 196 - height
        draw_emblem(pdf, CENTER_X - width / 2, bottom, height)
        middle = bottom + height / 2
        _ornament(pdf, middle, width / 2 + 22, PAGE_WIDTH / 2 - 16, mirror=False)
        _ornament(pdf, middle, width / 2 + 22, PAGE_WIDTH / 2 - 16, mirror=True)
        y = bottom - 22
    else:  # without the emblem asset: the title as text
        y = PAGE_HEIGHT - 236
        _centered(pdf, CENTER_X, y, "شهادة شكر وتقدير", 30, PURPLE, FONT_SEMIBOLD)
        y -= 28
    _centered(pdf, CENTER_X, y, "Certificate of Appreciation", 15, PURPLE, FONT_MEDIUM)
    _centered(pdf, CENTER_X, y - 22, subtitle, 10.5, PURPLE_MID)
    return y - 34


def _render_term(pdf: canvas.Canvas, design: CertificateDesign) -> None:
    _term_header(pdf, design)
    y = _term_title(pdf) - 62
    _centered(pdf, CENTER_X, y, f"تتقدم {_issuer(design)}", 20, PURPLE_DEEP, FONT_BOLD)
    y -= 34
    _centered(pdf, CENTER_X, y, "بخالص الشكر والتقدير لـ:", 16, PURPLE_DEEP)
    y -= 52
    _centered(pdf, CENTER_X, y, design.student_name, NAME_SIZE, PURPLE, FONT_BOLD)
    y -= 48
    y = _paragraph(pdf, CENTER_X, y, _term_text(design), 15, PURPLE_DEEP, TEXT_MAX_WIDTH, 28)
    _centered(pdf, CENTER_X, y - 20, CLOSING, 15, PURPLE_MID, FONT_MEDIUM)

    # footer
    pdf.setStrokeColor(LAVENDER_LINE)
    pdf.setLineWidth(0.8)
    pdf.line(60, 122, PAGE_WIDTH - 60, 122)
    qr_size = 66
    qr_x = PAGE_WIDTH - 60 - qr_size
    if design.verify_url:
        _qr(pdf, design.verify_url, qr_x, 36, qr_size)
    _verification_lines(pdf, design, qr_x - 12, 92)
    pdf.setFont(FONT, 8)
    pdf.setFillColor(MUTED)
    pdf.drawString(60, 92, "CEMF · Campus Event Management Framework")
    pdf.setFillColor(YELLOW)
    pdf.rect(0, 10, PAGE_WIDTH, 3, stroke=0, fill=1)
    pdf.setFillColor(PURPLE)
    pdf.rect(0, 0, PAGE_WIDTH, 10, stroke=0, fill=1)


# ---------------------------------------------------------------- attendance (landscape)


def _render_attendance(pdf: canvas.Canvas, design: CertificateDesign) -> None:
    """A light, landscape layout for everyday events."""
    w, h = LAND_WIDTH, LAND_HEIGHT
    cx = w / 2
    width = w - 180

    # thin purple and yellow rule at the top
    pdf.setFillColor(PURPLE)
    pdf.rect(0, h - 8, w, 8, stroke=0, fill=1)
    pdf.setFillColor(YELLOW)
    pdf.rect(0, h - 11, w, 3, stroke=0, fill=1)

    # top row: the club (right, as Arabic reads) and the CEMF mark (left)
    club = design.clubs[0] if design.clubs else None
    right = w - 56
    if club and club.logo and _image(pdf, club.logo, right - 46, h - 80, 46, 46):
        right -= 58
    if club:
        pdf.setFont(FONT_SEMIBOLD, 13)
        pdf.setFillColor(PURPLE)
        pdf.drawRightString(right, h - 52, shape(club.name))
    college = design.college_name_ar or design.college_name
    if college:
        pdf.setFont(FONT, 9.5)
        pdf.setFillColor(MUTED)
        pdf.drawRightString(right, h - 68, shape(college))
    if CEMF_LOGO.exists():
        _image(pdf, CEMF_LOGO, 56, h - 64, 76, 24)

    # title and text
    y = h - 178
    _centered(pdf, cx, y, "شهادة حضور", 30, PURPLE, FONT_SEMIBOLD, width)
    _centered(pdf, cx, y - 26, "Certificate of Attendance", 13, PURPLE_MID, FONT, width)
    pdf.setStrokeColor(YELLOW)
    pdf.setLineWidth(1.5)
    pdf.line(cx - 28, y - 42, cx + 28, y - 42)
    y -= 86
    verb = "تشهد" if (design.college_name_ar or design.college_name) else "يشهد"  # college / club
    _centered(pdf, cx, y, f"{verb} {_issuer(design)} بحضور:", 16, PURPLE_DEEP, FONT, width)
    y -= 46
    _centered(pdf, cx, y, design.student_name, 26, PURPLE, FONT_BOLD, width)
    y -= 40
    _paragraph(pdf, cx, y, _attendance_text(design), 15, PURPLE_DEEP, width, 26)

    # footer: verification on the right, QR next to it, platform name on the left
    pdf.setStrokeColor(LAVENDER_LINE)
    pdf.setLineWidth(0.8)
    pdf.line(56, 92, w - 56, 92)
    qr_size = 54
    qr_x = w - 56 - qr_size
    if design.verify_url:
        _qr(pdf, design.verify_url, qr_x, 24, qr_size)
    _verification_lines(pdf, design, qr_x - 10, 66, size=9)
    pdf.setFont(FONT, 8)
    pdf.setFillColor(MUTED)
    pdf.drawString(56, 30, "CEMF · Campus Event Management Framework")


# ---------------------------------------------------------------- entry point


def render(design: CertificateDesign) -> bytes:
    """The certificate as a one-page PDF."""
    buffer = io.BytesIO()
    if design.kind == "term":
        pdf = canvas.Canvas(buffer, pagesize=A4, initialFontName=FONT)
        title = "Certificate of Appreciation"
    else:
        pdf = canvas.Canvas(buffer, pagesize=(LAND_WIDTH, LAND_HEIGHT), initialFontName=FONT)
        title = "Certificate of Attendance"
    pdf.setTitle(f"{title} - {design.certificate_uid}")
    pdf.setAuthor("CEMF - Campus Event Management Framework")
    pdf.setSubject(design.student_name)
    if design.kind == "term":
        _render_term(pdf, design)
    else:
        _render_attendance(pdf, design)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def verify_url(certificate_uid: str) -> str:
    """The public page that confirms a certificate is genuine."""
    base = get_settings().frontend_url.rstrip("/")
    return f"{base}/pages/verify.html?code={certificate_uid}"
