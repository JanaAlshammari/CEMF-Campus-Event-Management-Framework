"""Tests for student profiles, LinkedIn/X links, club rosters and public club posts."""

import pytest

from services.club_service.models import ClubRole, GlobalRole, MembershipStatus
from services.club_service.schemas.profiles import normalize_linkedin, normalize_x
from services.club_service.tests.conftest import auth

PROFILES = "/api/v1/profiles"
CLUBS = "/api/v1/clubs"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


# ---------------------------------------------------------------- links


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        (
            "https://www.linkedin.com/in/sara-alqahtani/",
            "https://www.linkedin.com/in/sara-alqahtani",
        ),
        ("linkedin.com/in/sara", "https://www.linkedin.com/in/sara"),
        ("http://sa.linkedin.com/in/sara", "https://www.linkedin.com/in/sara"),
        ("", ""),
    ],
)
def test_linkedin_links_are_normalized(typed, stored):
    assert normalize_linkedin(typed) == stored


@pytest.mark.parametrize(
    "typed", ["https://evil.example/linkedin.com", "javascript:alert(1)", "https://linkedin.com/"]
)
def test_non_linkedin_links_are_rejected(typed):
    with pytest.raises(ValueError):
        normalize_linkedin(typed)


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("@sara_codes", "https://x.com/sara_codes"),
        ("https://twitter.com/sara_codes", "https://x.com/sara_codes"),
        ("x.com/sara_codes/status/1", "https://x.com/sara_codes"),
        ("", ""),
    ],
)
def test_x_links_and_handles_are_normalized(typed, stored):
    assert normalize_x(typed) == stored


@pytest.mark.parametrize("typed", ["@bad handle", "https://x.evil.com/sara", "@" + "a" * 16])
def test_invalid_x_links_are_rejected(typed):
    with pytest.raises(ValueError):
        normalize_x(typed)


# ---------------------------------------------------------------- profiles


def test_student_edits_own_profile(client, make_user, session):
    from services.club_service.models import College

    college = College(
        name="College of Engineering", short_name="Engineering", name_ar="كلية الهندسة"
    )
    session.add(college)
    session.commit()
    student = make_user(full_name="Noura")
    response = client.patch(
        f"{PROFILES}/me",
        headers=auth(student),
        json={
            "full_name": "Noura Alshammari",
            "major": "Software Engineering",
            "college_id": college.id,
            "department": "Computer Engineering",
            "bio": "أحب البرمجة وتنظيم الفعاليات",
            "linkedin_url": "linkedin.com/in/noura",
            "x_url": "@noura_dev",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["full_name"] == "Noura Alshammari"
    assert body["college_short_name"] == "Engineering" and body["college_name_ar"] == "كلية الهندسة"
    assert body["linkedin_url"] == "https://www.linkedin.com/in/noura"
    assert body["x_url"] == "https://x.com/noura_dev"
    assert body["is_me"] is True and body["email"] == student.email
    assert body["favorites"] == []

    cleared = client.patch(
        f"{PROFILES}/me", headers=auth(student), json={"x_url": "", "college_id": None}
    )
    assert cleared.json()["x_url"] == "" and cleared.json()["college_id"] is None


def test_bad_link_is_rejected_with_a_clear_message(client, make_user):
    student = make_user()
    response = client.patch(
        f"{PROFILES}/me", headers=auth(student), json={"linkedin_url": "https://example.com/me"}
    )
    assert response.status_code == 400
    assert "LinkedIn" in response.text


def test_others_see_profile_without_contact_details_or_favorites(
    client, make_user, make_club, add_member
):
    owner = make_user(full_name="Sara")
    viewer = make_user()
    club = make_club(name="AI Club")
    hidden = make_club(name="Hidden Club", is_active=False)
    add_member(owner, club, ClubRole.PRESIDENT)
    add_member(owner, hidden)
    client.put(f"{CLUBS}/{club.id}/favorite", headers=auth(owner))

    body = client.get(f"{PROFILES}/{owner.id}", headers=auth(viewer)).json()
    assert body["is_me"] is False
    assert body["email"] is None and body["favorites"] is None
    assert body["university_id"] is None and body["national_id"] is None
    assert [(c["club_name"], c["club_role"]) for c in body["clubs"]] == [("AI Club", "president")]

    mine = client.get(f"{PROFILES}/me", headers=auth(owner)).json()
    assert [f["club_name"] for f in mine["favorites"]] == ["AI Club"]


def test_pending_applications_are_not_shown_as_clubs(client, make_user, make_club, add_member):
    student = make_user()
    club = make_club()
    add_member(student, club, status=MembershipStatus.PENDING)
    assert client.get(f"{PROFILES}/{student.id}", headers=auth(make_user())).json()["clubs"] == []


def test_deactivated_profiles_are_hidden_except_from_admins(client, make_user):
    gone = make_user(is_active=False)
    assert client.get(f"{PROFILES}/{gone.id}", headers=auth(make_user())).status_code == 404
    admin = make_user(role=GlobalRole.ADMIN)
    assert client.get(f"{PROFILES}/{gone.id}", headers=auth(admin)).status_code == 200
    assert client.get(f"{PROFILES}/{gone.id}").status_code == 401


def test_profile_photo_upload_and_removal(client, make_user):
    student = make_user()
    uploaded = client.put(
        f"{PROFILES}/me/avatar",
        headers=auth(student),
        files={"file": ("me.png", PNG_BYTES, "image/png")},
    )
    assert uploaded.status_code == 200
    url = uploaded.json()["avatar_url"]
    assert url.startswith(f"{PROFILES}/{student.id}/avatar")
    assert client.get(url).content == PNG_BYTES  # public, for <img> tags
    bad = client.put(
        f"{PROFILES}/me/avatar",
        headers=auth(student),
        files={"file": ("x.png", b"MZ", "image/png")},
    )
    assert bad.status_code == 400
    removed = client.delete(f"{PROFILES}/me/avatar", headers=auth(student))
    assert removed.json()["avatar_url"] is None
    assert client.get(f"{PROFILES}/{student.id}/avatar").status_code == 404


# ---------------------------------------------------------------- roster


def test_roster_lists_accepted_members_leaders_first(client, make_user, make_club, add_member):
    club = make_club()
    member = make_user(full_name="Fahad")
    president = make_user(full_name="Sara")
    leader = make_user(full_name="Omar")
    pending = make_user(full_name="Pending Person")
    add_member(member, club)
    add_member(president, club, ClubRole.PRESIDENT)
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    add_member(pending, club, status=MembershipStatus.PENDING)

    roster = client.get(f"{CLUBS}/{club.id}/roster", headers=auth(make_user())).json()
    assert [(r["full_name"], r["club_role"]) for r in roster] == [
        ("Sara", "president"),
        ("Omar", "committee_leader"),
        ("Fahad", "member"),
    ]
    assert "email" not in roster[0]


# ---------------------------------------------------------------- posts


@pytest.fixture
def club_with_people(make_user, make_club, add_member):
    club = make_club(name="AI Club")
    people = {
        "president": make_user(full_name="Sara"),
        "leader": make_user(full_name="Omar"),
        "member": make_user(full_name="Fahad"),
        "other_member": make_user(full_name="Lama"),
        "outsider": make_user(full_name="Noura"),
    }
    add_member(people["president"], club, ClubRole.PRESIDENT)
    add_member(people["leader"], club, ClubRole.COMMITTEE_LEADER)
    add_member(people["member"], club)
    add_member(people["other_member"], club)
    return club, people


def _post(client, club, user, body="Hello club!"):
    return client.post(f"{CLUBS}/{club.id}/posts", headers=auth(user), json={"body": body})


def test_members_share_and_read_posts_newest_first(client, club_with_people):
    club, p = club_with_people
    first = _post(client, club, p["member"], "First post")
    assert first.status_code == 201, first.text
    assert first.json()["author"]["club_role"] == "member"
    _post(client, club, p["president"], "مرحبا بالجميع")

    feed = client.get(f"{CLUBS}/{club.id}/posts", headers=auth(p["other_member"])).json()
    assert feed["total"] == 2
    assert [x["body"] for x in feed["items"]] == ["مرحبا بالجميع", "First post"]
    assert feed["items"][1]["can_edit"] is False and feed["items"][1]["can_delete"] is False


def test_everyone_reads_posts_but_only_members_post(client, club_with_people, make_user):
    club, p = club_with_people
    _post(client, club, p["member"])
    read = client.get(f"{CLUBS}/{club.id}/posts", headers=auth(p["outsider"]))
    assert read.status_code == 200 and read.json()["total"] == 1
    assert read.json()["items"][0]["can_delete"] is False
    denied = _post(client, club, p["outsider"])
    assert denied.status_code == 403 and denied.json()["reason"] == "members_only"
    admin = make_user(role=GlobalRole.ADMIN)
    assert _post(client, club, admin).status_code == 403  # admins moderate, members post
    assert client.get(f"{CLUBS}/{club.id}/posts").status_code == 401


def test_posts_of_inactive_clubs_are_hidden(client, make_user, make_club, add_member, session):
    author = make_user()
    club = make_club()
    add_member(author, club)
    _post(client, club, author)
    club.is_active = False
    session.commit()
    viewer = make_user()
    assert client.get(f"{CLUBS}/{club.id}/posts", headers=auth(viewer)).status_code == 404
    assert client.get(f"{PROFILES}/{author.id}/posts", headers=auth(viewer)).json()["total"] == 0


def test_empty_or_too_long_posts_are_rejected(client, club_with_people):
    club, p = club_with_people
    assert _post(client, club, p["member"], "   ").status_code == 400
    assert _post(client, club, p["member"], "x" * 2001).status_code == 400


def test_author_edits_own_post_but_not_others(client, club_with_people):
    club, p = club_with_people
    post = _post(client, club, p["member"]).json()
    url = f"{CLUBS}/{club.id}/posts/{post['id']}"
    edited = client.patch(url, headers=auth(p["member"]), json={"body": "Updated"})
    assert edited.status_code == 200
    assert edited.json()["body"] == "Updated" and edited.json()["edited_at"] is not None
    assert client.patch(url, headers=auth(p["president"]), json={"body": "x"}).status_code == 403


def test_leaders_and_authors_can_delete_members_cannot(client, club_with_people):
    club, p = club_with_people
    a = _post(client, club, p["member"]).json()
    b = _post(client, club, p["member"]).json()
    c = _post(client, club, p["member"]).json()
    base = f"{CLUBS}/{club.id}/posts"
    assert client.delete(f"{base}/{a['id']}", headers=auth(p["other_member"])).status_code == 403
    assert client.delete(f"{base}/{a['id']}", headers=auth(p["leader"])).status_code == 204
    assert client.delete(f"{base}/{b['id']}", headers=auth(p["president"])).status_code == 204
    assert client.delete(f"{base}/{c['id']}", headers=auth(p["member"])).status_code == 204
    assert client.get(base, headers=auth(p["member"])).json()["total"] == 0


def test_profile_shows_all_posts_to_any_logged_in_user(client, make_user, make_club, add_member):
    author = make_user()
    stranger = make_user()
    ai, art = make_club(name="AI Club"), make_club(name="Art Club")
    add_member(author, ai)
    add_member(author, art)
    _post(client, ai, author, "AI update")
    _post(client, art, author, "Art update")

    seen = client.get(f"{PROFILES}/{author.id}/posts", headers=auth(stranger)).json()
    assert [x["body"] for x in seen["items"]] == ["Art update", "AI update"]
    assert {x["club_name"] for x in seen["items"]} == {"AI Club", "Art Club"}
    assert client.get(f"{PROFILES}/{author.id}/posts").status_code == 401
