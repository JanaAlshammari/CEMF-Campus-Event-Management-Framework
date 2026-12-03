"""Tests for the internal club lookup and emblem endpoints (used for certificates)."""

import base64

from services.club_service.models import College
from shared.storage import save_bytes

SERVICE_HEADERS = {"X-Service-Key": "test-internal-service-key"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def test_lookup_returns_names_and_colleges(client, make_club, session):
    college = College(
        name="College of Engineering", short_name="Engineering", name_ar="كلية الهندسة"
    )
    session.add(college)
    session.commit()
    club = make_club(name="Robotics Club")
    club.college_id = college.id
    plain = make_club(name="Chess Club")
    plain.college = "Deanship of Student Affairs"  # free-text college from before the list
    session.commit()

    url = "/api/v1/internal/clubs/lookup"
    assert client.post(url, json={"ids": [club.id]}).status_code == 403
    rows = client.post(url, headers=SERVICE_HEADERS, json={"ids": [club.id, plain.id, 999]}).json()
    by_id = {r["id"]: r for r in rows}
    assert set(by_id) == {club.id, plain.id}
    assert by_id[club.id]["college_name"] == "College of Engineering"
    assert by_id[club.id]["college_name_ar"] == "كلية الهندسة"
    assert by_id[plain.id]["college_name"] == "Deanship of Student Affairs"
    assert by_id[plain.id]["college_name_ar"] == "" and by_id[plain.id]["has_logo"] is False


def test_emblem_includes_the_logo(client, make_club, session):
    club = make_club(name="Photography Club")
    club.logo_path = save_bytes(PNG, "logos", ".png")
    session.commit()
    emblem = client.get(f"/api/v1/internal/clubs/{club.id}/emblem", headers=SERVICE_HEADERS).json()
    assert emblem["name"] == "Photography Club" and emblem["has_logo"] is True
    assert base64.b64decode(emblem["logo_base64"]) == PNG
    assert emblem["logo_content_type"] == "image/png"

    club.logo_path = "logos/missing.png"  # file deleted: the name is still printed
    session.commit()
    emblem = client.get(f"/api/v1/internal/clubs/{club.id}/emblem", headers=SERVICE_HEADERS).json()
    assert emblem["logo_base64"] is None
    assert (
        client.get("/api/v1/internal/clubs/999/emblem", headers=SERVICE_HEADERS).status_code == 404
    )
