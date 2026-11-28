"""Tests for club announcements: audiences, the campus feed, and who can post."""

from services.club_service.models import ClubFavorite, ClubRole, College, GlobalRole
from services.club_service.tests.conftest import auth

API = "/api/v1"


def _post(client, user, club_id, **fields):
    body = {"title": "Python workshop", "body": "Join us on Sunday.", "audience": "public"}
    body.update(fields)
    return client.post(f"{API}/clubs/{club_id}/announcements", headers=auth(user), json=body)


def _titles(response):
    return [a["title"] for a in response.json()["items"]]


def _club_with_leader(make_user, make_club, add_member, **club):
    leader = make_user(full_name="Leader")
    c = make_club(**club)
    add_member(leader, c, ClubRole.COMMITTEE_LEADER)
    return c, leader


# ---------------------------------------------------------------- posting


def test_organisers_post_announcements_as_the_club(client, make_user, make_club, add_member):
    club, leader = _club_with_leader(make_user, make_club, add_member)
    president = make_user()
    add_member(president, club, ClubRole.PRESIDENT)

    response = _post(client, leader, club.id, kind="workshop", event_id=42)
    assert response.status_code == 201, response.text
    a = response.json()
    assert (a["audience"], a["kind"], a["event_id"]) == ("public", "workshop", 42)
    assert a["author"] == {"id": leader.id, "full_name": "Leader"}
    assert a["can_manage"] is True
    assert _post(client, president, club.id, audience="members").status_code == 201
    admin = make_user(role=GlobalRole.ADMIN)
    assert _post(client, admin, club.id).status_code == 201


def test_members_and_outsiders_cannot_post_announcements(client, make_user, make_club, add_member):
    club, _ = _club_with_leader(make_user, make_club, add_member)
    member, outsider = make_user(), make_user()
    add_member(member, club)
    assert _post(client, member, club.id).status_code == 403
    assert _post(client, outsider, club.id).status_code == 403


def test_announcement_validation(client, make_user, make_club, add_member):
    club, leader = _club_with_leader(make_user, make_club, add_member)
    assert _post(client, leader, club.id, audience="everyone").status_code == 400
    assert _post(client, leader, club.id, title="x").status_code == 400
    assert _post(client, leader, club.id, body="").status_code == 400
    assert _post(client, leader, club.id, kind="party").status_code == 400


def test_inactive_club_cannot_post(client, make_user, make_club, add_member):
    club, _ = _club_with_leader(make_user, make_club, add_member, is_active=False)
    admin = make_user(role=GlobalRole.ADMIN)
    response = _post(client, admin, club.id)
    assert response.status_code == 409
    assert response.json()["reason"] == "club_inactive"


# ---------------------------------------------------------------- audiences


def test_members_only_announcements_are_hidden_from_non_members(
    client, make_user, make_club, add_member
):
    club, leader = _club_with_leader(make_user, make_club, add_member)
    member, outsider = make_user(), make_user()
    add_member(member, club)
    _post(client, leader, club.id, title="Open workshop")
    _post(client, leader, club.id, title="Members meeting", audience="members")
    url = f"{API}/clubs/{club.id}/announcements"

    as_member = client.get(url, headers=auth(member))
    assert _titles(as_member) == ["Members meeting", "Open workshop"]
    assert as_member.json()["includes_members_only"] is True
    assert as_member.json()["items"][0]["can_manage"] is False

    as_outsider = client.get(url, headers=auth(outsider))
    assert _titles(as_outsider) == ["Open workshop"]
    assert as_outsider.json()["includes_members_only"] is False

    admin = make_user(role=GlobalRole.ADMIN)
    assert len(_titles(client.get(url, headers=auth(admin)))) == 2


def test_campus_feed_shows_public_announcements_by_college(
    client, make_user, make_club, add_member, session
):
    eng = College(name="College of Engineering", short_name="Engineering", name_ar="كلية الهندسة")
    sci = College(name="College of Science", short_name="Science", name_ar="كلية العلوم")
    session.add_all([eng, sci])
    session.commit()
    robotics, leader = _club_with_leader(make_user, make_club, add_member, name="Robotics")
    robotics.college_id = eng.id
    chem, chem_leader = _club_with_leader(make_user, make_club, add_member, name="Chemistry")
    chem.college_id = sci.id
    session.commit()

    _post(client, leader, robotics.id, title="Robot build night", kind="workshop")
    _post(client, leader, robotics.id, title="Members only", audience="members")
    _post(client, chem_leader, chem.id, title="Lab volunteers", kind="volunteer_call")
    student = make_user()

    feed = client.get(f"{API}/announcements", headers=auth(student))
    assert _titles(feed) == ["Lab volunteers", "Robot build night"]
    first = feed.json()["items"][0]
    assert (first["club_name"], first["college_short_name"]) == ("Chemistry", "Science")

    by_college = client.get(f"{API}/announcements?college_id={eng.id}", headers=auth(student))
    assert _titles(by_college) == ["Robot build night"]
    by_kind = client.get(f"{API}/announcements?kind=volunteer_call", headers=auth(student))
    assert _titles(by_kind) == ["Lab volunteers"]


def test_feed_hides_inactive_clubs(client, make_user, make_club, add_member, session):
    club, leader = _club_with_leader(make_user, make_club, add_member)
    _post(client, leader, club.id, title="Old news")
    club.is_active = False
    session.commit()
    assert _titles(client.get(f"{API}/announcements", headers=auth(make_user()))) == []


def test_my_feed_has_my_clubs_and_public_news_of_favorites(
    client, make_user, make_club, add_member, session
):
    mine, leader = _club_with_leader(make_user, make_club, add_member)
    fav, fav_leader = _club_with_leader(make_user, make_club, add_member)
    other, other_leader = _club_with_leader(make_user, make_club, add_member)
    student = make_user()
    add_member(student, mine)
    session.add(ClubFavorite(user_id=student.id, club_id=fav.id))
    session.commit()

    _post(client, leader, mine.id, title="Mine public")
    _post(client, leader, mine.id, title="Mine members", audience="members")
    _post(client, fav_leader, fav.id, title="Fav public")
    _post(client, fav_leader, fav.id, title="Fav members", audience="members")
    _post(client, other_leader, other.id, title="Other public")

    feed = client.get(f"{API}/announcements?mine=true", headers=auth(student))
    assert _titles(feed) == ["Fav public", "Mine members", "Mine public"]

    newcomer = make_user()
    assert _titles(client.get(f"{API}/announcements?mine=true", headers=auth(newcomer))) == []


# ---------------------------------------------------------------- editing


def test_organisers_edit_and_delete(client, make_user, make_club, add_member):
    club, leader = _club_with_leader(make_user, make_club, add_member)
    president, member = make_user(), make_user()
    add_member(president, club, ClubRole.PRESIDENT)
    add_member(member, club)
    a = _post(client, leader, club.id, event_id=7).json()
    url = f"{API}/clubs/{club.id}/announcements/{a['id']}"

    assert client.patch(url, headers=auth(member), json={"title": "Hacked"}).status_code == 403
    edited = client.patch(
        url, headers=auth(president), json={"audience": "members", "event_id": None}
    )
    assert edited.status_code == 200
    assert (edited.json()["audience"], edited.json()["event_id"]) == ("members", None)
    assert edited.json()["title"] == "Python workshop"
    assert edited.json()["edited_at"] is not None

    assert client.delete(url, headers=auth(member)).status_code == 403
    assert client.delete(url, headers=auth(leader)).status_code == 204
    assert client.delete(url, headers=auth(leader)).status_code == 404


def test_announcement_of_another_club_is_not_found(client, make_user, make_club, add_member):
    club, leader = _club_with_leader(make_user, make_club, add_member)
    other, other_leader = _club_with_leader(make_user, make_club, add_member)
    a = _post(client, other_leader, other.id).json()
    url = f"{API}/clubs/{club.id}/announcements/{a['id']}"
    assert client.delete(url, headers=auth(leader)).status_code == 404


# ---------------------------------------------------------------- filters


def test_feed_filters_by_club_and_audience(client, make_user, make_club, add_member, session):
    robotics, leader = _club_with_leader(make_user, make_club, add_member, name="Robotics")
    chess, chess_leader = _club_with_leader(make_user, make_club, add_member, name="Chess")
    student = make_user()
    add_member(student, robotics)
    session.add(ClubFavorite(user_id=student.id, club_id=chess.id))
    session.commit()
    _post(client, leader, robotics.id, title="Robot workshop")
    _post(client, leader, robotics.id, title="Robot meeting", audience="members")
    _post(client, chess_leader, chess.id, title="Chess night")

    def feed(**params):
        return _titles(client.get(f"{API}/announcements", headers=auth(student), params=params))

    assert feed(club_id=robotics.id) == ["Robot workshop"]
    assert feed(club_id=chess.id) == ["Chess night"]
    assert feed(mine="true", club_id=robotics.id) == ["Robot meeting", "Robot workshop"]
    assert feed(mine="true", audience="members") == ["Robot meeting"]
    assert feed(mine="true", audience="public") == ["Chess night", "Robot workshop"]
    assert feed(audience="members") == []  # the campus feed is public only
    assert (
        client.get(
            f"{API}/announcements", headers=auth(student), params={"audience": "secret"}
        ).status_code
        == 400
    )


def test_club_announcements_filter_by_audience(client, make_user, make_club, add_member):
    club, leader = _club_with_leader(make_user, make_club, add_member)
    outsider = make_user()
    _post(client, leader, club.id, title="Open workshop")
    _post(client, leader, club.id, title="Members meeting", audience="members")
    url = f"{API}/clubs/{club.id}/announcements"
    assert _titles(client.get(f"{url}?audience=members", headers=auth(leader))) == [
        "Members meeting"
    ]
    assert _titles(client.get(f"{url}?audience=public", headers=auth(leader))) == ["Open workshop"]
    assert _titles(client.get(f"{url}?audience=members", headers=auth(outsider))) == []


def test_feed_clubs_for_the_club_filter(client, make_user, make_club, add_member, session):
    eng = College(name="College of Engineering", short_name="Engineering", name_ar="كلية الهندسة")
    session.add(eng)
    session.commit()
    robotics = make_club(name="robotics")
    robotics.college_id = eng.id
    art, chess = make_club(name="Art"), make_club(name="Chess")
    make_club(name="Closed", is_active=False)
    student = make_user()
    add_member(student, chess)
    session.add(ClubFavorite(user_id=student.id, club_id=robotics.id))
    session.commit()
    url = f"{API}/announcements/clubs"

    campus = client.get(url, headers=auth(student)).json()
    assert [c["name"] for c in campus] == ["Art", "Chess", "robotics"]
    by_college = client.get(url, headers=auth(student), params={"college_id": eng.id}).json()
    assert [c["name"] for c in by_college] == ["robotics"]
    mine = client.get(url, headers=auth(student), params={"mine": "true"}).json()
    assert mine == [
        {"id": chess.id, "name": "Chess", "is_member": True},
        {"id": robotics.id, "name": "robotics", "is_member": False},
    ]
    assert art.id not in [c["id"] for c in mine]
