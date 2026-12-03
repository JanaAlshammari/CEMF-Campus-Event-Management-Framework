"""Tests for automatic certificate generation and owner-only download."""

import re

from services.attendance_service.database import db
from services.attendance_service.models import Certificate
from services.attendance_service.services import certificates as certificate_service
from services.attendance_service.tests.conftest import (
    ADMIN,
    LEADER,
    STUDENT,
    STUDENT2,
    open_check_in,
    publish_all,
    scan,
)

UID_RE = re.compile(r"^CEMF-\d{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")


def _my_certificates(client, headers=STUDENT):
    publish_all()  # students only see published certificates
    return client.get("/api/v1/certificates/me", headers=headers).json()


def test_certificates_stay_hidden_until_published(client):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    assert client.get("/api/v1/certificates/me", headers=STUDENT).json() == []
    with db.session() as session:
        uid = session.query(Certificate).one().certificate_uid
    assert client.get(f"/api/v1/certificates/{uid}/download", headers=STUDENT).status_code == 404
    assert client.get(f"/api/v1/certificates/verify/{uid}").status_code == 404
    publish_all()
    assert (
        client.get("/api/v1/certificates/me", headers=STUDENT).json()[0]["certificate_uid"] == uid
    )
    assert client.get(f"/api/v1/certificates/verify/{uid}").status_code == 200


def test_certificate_is_generated_in_background_after_check_in(client):
    open_check_in(client)
    assert scan(client, "AAAA-AAAA-AAAA").json()["certificate_status"] == "pending"
    # TestClient finishes background tasks before returning, so the PDF exists now
    certs = _my_certificates(client)
    assert len(certs) == 1
    cert = certs[0]
    assert cert["status"] == "issued"
    assert UID_RE.match(cert["certificate_uid"])
    assert cert["club_name"] == "Computer Science Club"
    assert cert["issued_at"] is not None


def test_owner_downloads_pdf(client):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    cert = _my_certificates(client)[0]
    response = client.get(cert["download_url"], headers=STUDENT)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    assert cert["certificate_uid"] in response.headers["content-disposition"]


def test_nobody_else_can_download(client):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    url = _my_certificates(client)[0]["download_url"]
    for other in (STUDENT2, LEADER, ADMIN):
        assert client.get(url, headers=other).status_code == 404
    assert client.get(url).status_code == 401
    assert _my_certificates(client, STUDENT2) == []


def test_certificate_ids_are_unique(client):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    scan(client, "BBBB-BBBB-BBBB")
    a = _my_certificates(client, STUDENT)[0]["certificate_uid"]
    b = _my_certificates(client, STUDENT2)[0]["certificate_uid"]
    assert a != b


def test_failed_background_render_is_retried_on_download(client, monkeypatch):
    real_render = certificate_service.render_pdf

    def broken(_certificate):
        raise RuntimeError("disk full")

    monkeypatch.setattr(certificate_service, "render_pdf", broken)
    open_check_in(client)
    assert scan(client, "AAAA-AAAA-AAAA").status_code == 201  # check-in itself still succeeds
    cert = _my_certificates(client)[0]
    assert cert["status"] == "failed"
    with db.session() as session:
        assert session.query(Certificate).one().error == "disk full"

    monkeypatch.setattr(certificate_service, "render_pdf", real_render)
    response = client.get(cert["download_url"], headers=STUDENT)
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")
    assert _my_certificates(client)[0]["status"] == "issued"


def test_render_pdf_produces_a_document():
    from datetime import datetime, timezone

    certificate = Certificate(
        certificate_uid="CEMF-2026-ABCD-EFGH",
        event_id=1,
        user_id=1,
        student_name="Noura Alshammari",
        event_title="Intro to Python Workshop",
        club_name="Computer Science Club",
        event_start=datetime(2026, 12, 10, 13, tzinfo=timezone.utc),
        event_end=datetime(2026, 12, 10, 15, tzinfo=timezone.utc),
    )
    pdf = certificate_service.render_pdf(certificate)
    assert pdf.startswith(b"%PDF") and len(pdf) > 1000


def test_arabic_names_use_the_bundled_font_and_are_shaped():
    from datetime import datetime, timezone

    name = "نورة الشمري"  # Arabic name
    text, font = certificate_service.prepare_text(name, bold=True)
    assert font == "PlexArabic-Bold"  # the certificate typeface
    assert text != name  # letters joined into presentation forms and reordered
    assert all("ﹰ" <= ch <= "﻿" or ch == " " for ch in text)
    assert certificate_service.prepare_text("Noura Alshammari") == (
        "Noura Alshammari",
        "PlexArabic",
    )

    certificate = Certificate(
        certificate_uid="CEMF-2026-ABCD-EFGH",
        event_id=1,
        user_id=1,
        student_name=name,
        event_title="Intro to Python",
        club_name="نادي علوم الحاسب",
        event_start=datetime(2026, 12, 10, 13, tzinfo=timezone.utc),
        event_end=datetime(2026, 12, 10, 15, tzinfo=timezone.utc),
    )
    pdf = certificate_service.render_pdf(certificate)
    assert pdf.startswith(b"%PDF")
    assert b"IBMPlexSansArabic" in pdf  # the Arabic-capable font is embedded
