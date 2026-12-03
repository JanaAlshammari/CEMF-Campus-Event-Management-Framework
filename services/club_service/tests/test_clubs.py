"""Tests for club creation, search, profile edits, logos and president assignment."""

from services.club_service.models import ClubRole, GlobalRole
from services.club_service.tests.conftest import auth

CLUBS = "/api/v1/clubs"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def test_admin_creates_club_with_president(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN)
    sara = make_user(full_name="Sara")
    response = client.post(
        CLUBS,
        headers=auth(admin),
        json={"name": "AI Club", "description": "Machine learning", "president_user_id": sara.id},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["president"]["id"] == sara.id
    assert body["member_count"] == 1


def test_student_cannot_create_club(client, make_user):
    student = make_user()
    assert client.post(CLUBS, headers=auth(student), json={"name": "X Club"}).status_code == 403


def test_duplicate_club_name_is_case_insensitive(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    make_club(name="Chess Club")
    response = client.post(CLUBS, headers=auth(admin), json={"name": "chess club"})
    assert response.status_code == 409


def test_browsing_clubs_requires_login(client, make_club):
    club = make_club()
    assert client.get(CLUBS).status_code == 401
    assert client.get(f"{CLUBS}/{club.id}").status_code == 401


def test_browse_and_search_hides_inactive(client, make_user, make_club):
    student = make_user()
    make_club(name="Robotics Club")
    make_club(name="Chess Club")
    make_club(name="Retired Robotics", is_active=False)
    assert client.get(CLUBS, headers=auth(student)).json()["total"] == 2
    found = client.get(CLUBS, params={"q": "robot"}, headers=auth(student)).json()["items"]
    assert [c["name"] for c in found] == ["Robotics Club"]
    # students can't see inactive clubs even if they ask for them
    asked = client.get(CLUBS, params={"include_inactive": True}, headers=auth(student)).json()
    assert asked["total"] == 2


def test_admin_can_include_inactive_clubs(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    make_club()
    make_club(is_active=False)
    response = client.get(CLUBS, params={"include_inactive": True}, headers=auth(admin))
    assert response.json()["total"] == 2


def test_search_treats_wildcards_literally(client, make_user, make_club):
    make_club(name="Chess Club")
    response = client.get(CLUBS, params={"q": "%"}, headers=auth(make_user()))
    assert response.json()["total"] == 0


def test_inactive_club_visible_to_admin_only(client, make_user, make_club):
    admin, student = make_user(role=GlobalRole.ADMIN), make_user()
    club = make_club(is_active=False)
    assert client.get(f"{CLUBS}/{club.id}", headers=auth(student)).status_code == 404
    assert client.get(f"{CLUBS}/{club.id}", headers=auth(admin)).status_code == 200


def test_president_edits_profile_but_not_active_flag(client, make_user, make_club, add_member):
    president = make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    url = f"{CLUBS}/{club.id}"
    response = client.patch(url, headers=auth(president), json={"description": "Updated"})
    assert response.status_code == 200
    assert response.json()["description"] == "Updated"
    assert client.patch(url, headers=auth(president), json={"is_active": False}).status_code == 403


def test_committee_leader_cannot_edit_profile(client, make_user, make_club, add_member):
    leader = make_user()
    club = make_club()
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    response = client.patch(f"{CLUBS}/{club.id}", headers=auth(leader), json={"description": "x"})
    assert response.status_code == 403


def test_president_of_other_club_cannot_edit(client, make_user, make_club, add_member):
    president = make_user()
    own, other = make_club(), make_club()
    add_member(president, own, ClubRole.PRESIDENT)
    response = client.patch(f"{CLUBS}/{other.id}", headers=auth(president), json={"name": "Mine"})
    assert response.status_code == 403


def test_logo_upload_and_download(client, make_user, make_club, add_member):
    president = make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    response = client.put(
        f"{CLUBS}/{club.id}/logo",
        headers=auth(president),
        files={"file": ("logo.png", PNG_BYTES, "image/png")},
    )
    assert response.status_code == 200
    logo_url = response.json()["logo_url"]
    download = client.get(logo_url)
    assert download.status_code == 200
    assert download.content == PNG_BYTES


def test_logo_rejects_wrong_type_and_fake_content(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    club = make_club()
    url = f"{CLUBS}/{club.id}/logo"
    pdf = client.put(
        url, headers=auth(admin), files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}
    )
    fake = client.put(
        url, headers=auth(admin), files={"file": ("a.png", b"MZ-not-png", "image/png")}
    )
    assert pdf.status_code == 400
    assert fake.status_code == 400


def test_logo_rejects_oversized_file(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    club = make_club()
    big = PNG_BYTES + b"\x00" * (2 * 1024 * 1024)
    response = client.put(
        f"{CLUBS}/{club.id}/logo",
        headers=auth(admin),
        files={"file": ("big.png", big, "image/png")},
    )
    assert response.status_code == 400


def test_reassigning_president_demotes_previous(client, make_user, make_club, add_member):
    admin = make_user(role=GlobalRole.ADMIN)
    old, new = make_user(full_name="Old"), make_user(full_name="New")
    club = make_club()
    add_member(old, club, ClubRole.PRESIDENT)
    response = client.put(
        f"{CLUBS}/{club.id}/president", headers=auth(admin), json={"user_id": new.id}
    )
    assert response.status_code == 200
    assert response.json()["president"]["id"] == new.id
    old_access = client.get(f"{CLUBS}/{club.id}/access", headers=auth(old)).json()
    assert old_access["club_role"] == "member"


def test_admin_cannot_be_club_president(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    club = make_club()
    response = client.put(
        f"{CLUBS}/{club.id}/president", headers=auth(admin), json={"user_id": admin.id}
    )
    assert response.status_code == 400


def test_clubs_have_an_arabic_name_and_bio(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    student = make_user()
    created = client.post(
        CLUBS,
        headers=auth(admin),
        json={
            "name": "Programming Club",
            "name_ar": "نادي البرمجة",
            "description": "Problem solving and workshops.",
            "description_ar": "يعزز مهارات البرمجة وحل المشكلات.",
        },
    ).json()
    assert created["name_ar"] == "نادي البرمجة"
    assert created["description_ar"] == "يعزز مهارات البرمجة وحل المشكلات."
    # either language finds the club
    found = client.get(CLUBS, params={"q": "البرمجة"}, headers=auth(student)).json()["items"]
    assert [c["id"] for c in found] == [created["id"]]
    # only the fields sent change; "" clears the Arabic name
    updated = client.patch(
        f"{CLUBS}/{created['id']}", headers=auth(admin), json={"name_ar": ""}
    ).json()
    assert updated["name_ar"] == "" and updated["description_ar"].startswith("يعزز")
    # clubs created without them return empty strings
    assert client.get(f"{CLUBS}/{make_club().id}", headers=auth(student)).json()["name_ar"] == ""
