"""Tests for the full club profile: fields, validation, leadership and history."""

from datetime import datetime

from services.club_service.models import ClubRole, GlobalRole
from services.club_service.tests.conftest import auth

CLUBS = "/api/v1/clubs"
PROFILE = {
    "founded_year": 2015,
    "college": "College of Computer Science and Information Technology",
    "department": "Computer Science",
    "achievements": [
        {"year": 2025, "title": "1st place, national hackathon", "description": "Team of 4"},
        {"title": "100 members"},
    ],
    "leadership_history": [{"name": "Reem Alzahrani", "role": "President", "term": "2022–2023"}],
}


def test_admin_creates_club_with_full_profile(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN)
    response = client.post(CLUBS, headers=auth(admin), json={"name": "AI Club", **PROFILE})
    assert response.status_code == 201
    body = response.json()
    assert body["founded_year"] == 2015
    assert body["college"].startswith("College of Computer Science")
    assert body["achievements"][0]["title"] == "1st place, national hackathon"
    assert body["achievements"][1] == {"year": None, "title": "100 members", "description": ""}
    assert body["leadership_history"][0]["name"] == "Reem Alzahrani"


def test_profile_page_lists_current_leaders_without_contact_details(
    client, make_user, make_club, add_member
):
    president = make_user(full_name="Sara Alqahtani")
    leader = make_user(full_name="Omar Alharbi")
    member = make_user(full_name="Fahad")
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    add_member(member, club)
    profile = client.get(f"{CLUBS}/{club.id}", headers=auth(member)).json()
    assert [(x["full_name"], x["club_role"]) for x in profile["leaders"]] == [
        ("Sara Alqahtani", "president"),
        ("Omar Alharbi", "committee_leader"),
    ]
    assert "email" not in profile["leaders"][0]
    assert profile["member_count"] == 3


def test_president_edits_profile_fields_and_can_clear_the_year(
    client, make_user, make_club, add_member
):
    president = make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    url = f"{CLUBS}/{club.id}"
    assert client.patch(url, headers=auth(president), json=PROFILE).status_code == 200
    cleared = client.patch(url, headers=auth(president), json={"founded_year": None}).json()
    assert cleared["founded_year"] is None
    assert cleared["department"] == "Computer Science"  # untouched fields stay
    emptied = client.patch(url, headers=auth(president), json={"achievements": []}).json()
    assert emptied["achievements"] == []


def test_profile_validation(client, make_user, make_club, add_member):
    president = make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    url = f"{CLUBS}/{club.id}"
    for bad in (
        {"founded_year": 1850},
        {"achievements": [{"title": "x"}]},
        {"achievements": [{"title": "Valid", "year": 3000}]},
        {"leadership_history": [{"name": ""}]},
        {"achievements": [{"title": f"Award {i}"} for i in range(51)]},
    ):
        assert client.patch(url, headers=auth(president), json=bad).status_code == 400, bad


def test_committee_leader_cannot_edit_profile(client, make_user, make_club, add_member):
    leader = make_user()
    club = make_club()
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    response = client.patch(f"{CLUBS}/{club.id}", headers=auth(leader), json={"college": "x"})
    assert response.status_code == 403


def test_replacing_the_president_adds_them_to_leadership_history(
    client, make_user, make_club, add_member
):
    admin = make_user(role=GlobalRole.ADMIN)
    old, new = make_user(full_name="Old President"), make_user(full_name="New President")
    club = make_club()
    add_member(old, club, ClubRole.PRESIDENT)
    client.patch(
        f"{CLUBS}/{club.id}",
        headers=auth(admin),
        json={"leadership_history": [{"name": "Founder", "term": "2015–2016"}]},
    )
    client.put(f"{CLUBS}/{club.id}/president", headers=auth(admin), json={"user_id": new.id})
    profile = client.get(f"{CLUBS}/{club.id}", headers=auth(admin)).json()
    year = datetime.now().year
    assert profile["leadership_history"][0] == {
        "name": "Old President",
        "role": "President",
        "term": str(year),
    }
    assert profile["leadership_history"][1]["name"] == "Founder"  # existing entries kept
    assert profile["leaders"][0]["full_name"] == "New President"
    assert profile["leaders"][0]["since"] is not None


def test_promoting_a_leader_records_since(client, make_user, make_club, add_member):
    president, member = make_user(), make_user(full_name="Noura")
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    add_member(member, club)
    client.put(
        f"{CLUBS}/{club.id}/members/{member.id}/role",
        headers=auth(president),
        json={"club_role": "committee_leader"},
    )
    leaders = client.get(f"{CLUBS}/{club.id}", headers=auth(member)).json()["leaders"]
    noura = next(x for x in leaders if x["full_name"] == "Noura")
    assert noura["club_role"] == "committee_leader" and noura["since"] is not None
