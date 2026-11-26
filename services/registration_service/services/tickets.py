"""Ticket codes and QR images."""

import base64
import io
import secrets

import qrcode
from qrcode.constants import ERROR_CORRECT_M

# No 0/O, 1/I/L: codes are easy to read aloud and type in manually at check-in.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def new_ticket_code() -> str:
    """Return a random, human-friendly ticket code like ``K7QX-9MPA-3TRZ`` (~59 bits)."""
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(12))
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}"


def normalize_ticket_code(code: str) -> str:
    """Normalise manual input: uppercase, no spaces, dashes re-inserted."""
    raw = "".join(ch for ch in code.upper() if ch.isalnum())
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}" if len(raw) == 12 else code.strip().upper()


def qr_png_data_uri(ticket_code: str) -> str:
    """Render a QR code that encodes only the ticket code, as a PNG data URI."""
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=8, border=2)
    qr.add_data(ticket_code)
    qr.make(fit=True)
    buffer = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
