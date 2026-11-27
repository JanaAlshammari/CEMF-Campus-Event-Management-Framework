"""Tests for colleges (Clubs page tabs) and favorite clubs."""

from services.club_service.models import ClubRole, GlobalRole
from services.club_service.tests.conftest import auth

COLLEGES = "/api/v1/colleges"
CLUBS = "/api/v1/clubs"
CS = {
    "name": "College of Computer Science and Information Technology",
    "short_name": "Computer Science",
    "name_ar": "كلية علوم الحاسب وتقنية المعلومات",
    "sort_order": 1,
}


def _college(client, admin, **overrides):
    response = client.post(COLLEGES, headers=auth(admin), json={**CS, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------- colleges


def test_admin_manages_colleges_listed_in_tab_order(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN)
    student = make_user()
    _college(client, admin, name="College of Medicine", short_name="Medicine", sort_order=3)
    cs = _college(client, admin)
    assert cs["name_ar"] == CS["name_ar"]

    listed = client.get(COLLEGES, headers=auth(student)).json()
    assert [c["short_name"] for c in listed] == ["Computer Science", "Medicine"]
    assert listed[0]["club_count"] == 0

    renamed = client.patch(
        f"{COLLEGES}/{cs['id']}", headers=auth(admin), json={"short_name": "CS & IT"}
    )
    assert renamed.status_code == 200
    assert renamed.json()["short_name"] == "CS & IT"


def test_college_names_are_unique_ignoring_case(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN)
    _college(client, admin)
    duplicate = client.post(COLLEGES, headers=auth(admin), json={**CS, "name": CS["name"].upper()})
    assert duplicate.status_code == 409


def test_only_admins_manage_colleges_and_visitors_cannot_list(client, make_user):
    student = make_user()
    assert client.post(COLLEGES, headers=auth(student), json=CS).status_code == 403
    assert client.get(COLLEGES).status_code == 401


def test_college_with_clubs_cannot_be_deleted(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    cs = _college(client, admin)
    club = make_club()
    client.patch(f"{CLUBS}/{club.id}", headers=auth(admin), json={"college_id": cs["id"]})

    blocked = client.delete(f"{COLLEGES}/{cs['id']}", headers=auth(admin))
    assert blocked.status_code == 409
    assert blocked.json()["reason"] == "college_has_clubs"

    client.patch(f"{CLUBS}/{club.id}", headers=auth(admin), json={"college_id": None})
    assert client.delete(f"{COLLEGES}/{cs['id']}", headers=auth(admin)).status_code == 204


def test_club_linked_to_college_shows_its_names_and_filters_by_college(
    client, make_user, make_club
):
    admin = make_user(role=GlobalRole.ADMIN)
    student = make_user()
    cs = _college(client, admin)
    med = _college(client, admin, name="College of Medicine", short_name="Medicine")
    ai = client.post(
        CLUBS, headers=auth(admin), json={"name": "AI Club", "college_id": cs["id"]}
    ).json()
    client.post(CLUBS, headers=auth(admin), json={"name": "Health Club", "college_id": med["id"]})
    make_club(name="Chess Club")  # no college

    assert ai["college"] == CS["name"]
    assert ai["college_short_name"] == "Computer Science"
    assert ai["college_name_ar"] == CS["name_ar"]

    in_cs = client.get(CLUBS, headers=auth(student), params={"college_id": cs["id"]}).json()
    assert [c["name"] for c in in_cs["items"]] == ["AI Club"]
    everything = client.get(CLUBS, headers=auth(student)).json()
    assert everything["total"] == 3
    counts = {
        c["short_name"]: c["club_count"] for c in client.get(COLLEGES, headers=auth(student)).json()
    }
    assert counts == {"Computer Science": 1, "Medicine": 1}


def test_choosing_a_college_replaces_the_free_text_one(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    cs = _college(client, admin)
    club = make_club()
    client.patch(f"{CLUBS}/{club.id}", headers=auth(admin), json={"college": "Old free text"})
    assert (
        client.get(f"{CLUBS}/{club.id}", headers=auth(admin)).json()["college"] == "Old free text"
    )

    linked = client.patch(f"{CLUBS}/{club.id}", headers=auth(admin), json={"college_id": cs["id"]})
    assert linked.json()["college"] == CS["name"]
    unlinked = client.patch(f"{CLUBS}/{club.id}", headers=auth(admin), json={"college_id": None})
    assert unlinked.json()["college_id"] is None
    assert unlinked.json()["college"] == ""  # the old free text was cleared


def test_unknown_college_is_rejected(client, make_user, make_club, add_member):
    president = make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    response = client.patch(f"{CLUBS}/{club.id}", headers=auth(president), json={"college_id": 999})
    assert response.status_code == 400
    assert response.json()["reason"] == "unknown_college"


# ---------------------------------------------------------------- favorites


def test_student_favorites_a_club_without_being_a_member(client, make_user, make_club):
    student = make_user()
    club = make_club(name="Photography Club")
    other = make_club(name="Debate Club")

    added = client.put(f"{CLUBS}/{club.id}/favorite", headers=auth(student))
    assert added.status_code == 200 and added.json() == {"club_id": club.id, "is_favorite": True}
    assert client.put(f"{CLUBS}/{club.id}/favorite", headers=auth(student)).status_code == 200

    listing = client.get(CLUBS, headers=auth(student)).json()["items"]
    assert {c["name"]: c["is_favorite"] for c in listing} == {
        "Debate Club": False,
        "Photography Club": True,
    }
    assert client.get(f"{CLUBS}/{club.id}", headers=auth(student)).json()["is_favorite"] is True
    assert client.get(f"{CLUBS}/{other.id}", headers=auth(student)).json()["is_favorite"] is False

    favorites = client.get(CLUBS, headers=auth(student), params={"favorites": "true"}).json()
    assert [c["name"] for c in favorites["items"]] == ["Photography Club"]


def test_favorites_are_personal(client, make_user, make_club):
    sara, omar = make_user(), make_user()
    club = make_club()
    client.put(f"{CLUBS}/{club.id}/favorite", headers=auth(sara))
    assert client.get(f"{CLUBS}/{club.id}", headers=auth(omar)).json()["is_favorite"] is False
    assert client.get(CLUBS, headers=auth(omar), params={"favorites": "true"}).json()["total"] == 0


def test_removing_a_favorite(client, make_user, make_club):
    student = make_user()
    club = make_club()
    client.put(f"{CLUBS}/{club.id}/favorite", headers=auth(student))
    removed = client.delete(f"{CLUBS}/{club.id}/favorite", headers=auth(student))
    assert removed.json() == {"club_id": club.id, "is_favorite": False}
    assert client.delete(f"{CLUBS}/{club.id}/favorite", headers=auth(student)).status_code == 200
    assert (
        client.get(CLUBS, headers=auth(student), params={"favorites": "true"}).json()["total"] == 0
    )


def test_favorites_combine_with_the_college_filter(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    student = make_user()
    cs = _college(client, admin)
    in_cs = client.post(
        CLUBS, headers=auth(admin), json={"name": "AI Club", "college_id": cs["id"]}
    )
    outside = make_club(name="Chess Club")
    for club_id in (in_cs.json()["id"], outside.id):
        client.put(f"{CLUBS}/{club_id}/favorite", headers=auth(student))
    both = client.get(
        CLUBS, headers=auth(student), params={"favorites": "true", "college_id": cs["id"]}
    ).json()
    assert [c["name"] for c in both["items"]] == ["AI Club"]


def test_cannot_favorite_unknown_or_inactive_club(client, make_user, make_club):
    student = make_user()
    inactive = make_club(is_active=False)
    assert client.put(f"{CLUBS}/999/favorite", headers=auth(student)).status_code == 404
    assert client.put(f"{CLUBS}/{inactive.id}/favorite", headers=auth(student)).status_code == 404
    assert client.put(f"{CLUBS}/{inactive.id}/favorite").status_code == 401
