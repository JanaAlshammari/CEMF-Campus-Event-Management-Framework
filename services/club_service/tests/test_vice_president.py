"""The Vice President role: same club permissions as the president, appointed by the president."""

import pytest

from services.club_service.models import ClubRole, GlobalRole, MembershipStatus
from services.club_service.tests.conftest import auth

API = "/api/v1"


@pytest.fixture
def club_team(make_user, make_club, add_member):
    club = make_club(name="Chess Club")
    people = {
        "president": make_user(full_name="Pres"),
        "vp": make_user(full_name="Vera Vice"),
        "leader": make_user(full_name="Lee Leader"),
        "member": make_user(full_name="Mo Member"),
        "member2": make_user(full_name="Max Member"),
        "applicant": make_user(full_name="Applicant"),
    }
    add_member(people["president"], club, ClubRole.PRESIDENT)
    add_member(people["vp"], club, ClubRole.VICE_PRESIDENT)
    add_member(people["leader"], club, ClubRole.COMMITTEE_LEADER)
    add_member(people["member"], club)
    add_member(people["member2"], club)
    add_member(people["applicant"], club, status=MembershipStatus.PENDING)
    return club, people


def _set_role(client, actor, club, user, role):
    return client.put(
        f"{API}/clubs/{club.id}/members/{user.id}/role",
        headers=auth(actor),
        json={"club_role": role},
    )


def test_vice_president_has_the_presidents_club_permissions(client, club_team):
    club, p = club_team
    access = client.get(f"{API}/clubs/{club.id}/access", headers=auth(p["vp"])).json()
    assert access["club_role"] == "vice_president"
    assert access["can_manage_club"] and access["can_manage_events"]
    assert access["can_review_applications"]

    vp = auth(p["vp"])
    assert client.get(f"{API}/clubs/{club.id}/members", headers=vp).status_code == 200
    r = client.get(f"{API}/clubs/{club.id}/applications", headers=vp)
    assert r.status_code == 200 and len(r.json()) == 1
    r = client.post(
        f"{API}/clubs/{club.id}/announcements",
        headers=vp,
        json={"title": "Club night", "body": "Friday at 7.", "audience": "members"},
    )
    assert r.status_code == 201
    r = client.post(f"{API}/clubs/{club.id}/committees", headers=vp, json={"name": "Media"})
    assert r.status_code == 201
    assert _set_role(client, p["vp"], club, p["member"], "committee_leader").status_code == 200


def test_vice_president_is_listed_after_the_president(client, club_team):
    club, p = club_team
    profile = client.get(f"{API}/clubs/{club.id}", headers=auth(p["member"])).json()
    assert [(x["full_name"], x["club_role"]) for x in profile["leaders"]] == [
        ("Pres", "president"),
        ("Vera Vice", "vice_president"),
        ("Lee Leader", "committee_leader"),
    ]
    members = client.get(f"{API}/clubs/{club.id}/members", headers=auth(p["president"])).json()
    assert [m["club_role"] for m in members][:3] == [
        "president",
        "vice_president",
        "committee_leader",
    ]


def test_only_the_president_or_an_admin_changes_the_vice_president(client, club_team, make_user):
    club, p = club_team
    # the vice president can't appoint another or step themselves down
    assert _set_role(client, p["vp"], club, p["member"], "vice_president").status_code == 403
    assert _set_role(client, p["vp"], club, p["vp"], "member").status_code == 403
    assert _set_role(client, p["leader"], club, p["member"], "vice_president").status_code == 403

    # one vice president per club
    r = _set_role(client, p["president"], club, p["member"], "vice_president")
    assert r.status_code == 409 and r.json()["reason"] == "vice_president_exists"

    assert _set_role(client, p["president"], club, p["vp"], "member").status_code == 200
    r = _set_role(client, p["president"], club, p["member"], "vice_president")
    assert r.status_code == 200 and r.json()["club_role"] == "vice_president"
    admin = make_user(role=GlobalRole.ADMIN)
    assert _set_role(client, admin, club, p["member"], "member").status_code == 200
    assert _set_role(client, admin, club, p["member2"], "vice_president").status_code == 200


def test_vice_president_can_open_every_chat_group_and_moderate(client, club_team):
    club, p = club_team
    r = client.post(
        f"{API}/clubs/{club.id}/committees", headers=auth(p["president"]), json={"name": "Events"}
    )
    assert r.status_code == 201
    names = [c["name"] for c in client.get(f"{API}/chat/channels", headers=auth(p["vp"])).json()]
    assert names == ["Club members", "Events committee", "Leadership"]

    members_channel = next(
        c["id"]
        for c in client.get(f"{API}/chat/channels", headers=auth(p["member"])).json()
        if c["kind"] == "members"
    )
    msg = client.post(
        f"{API}/chat/channels/{members_channel}/messages",
        headers=auth(p["member"]),
        json={"body": "Hi"},
    ).json()
    r = client.delete(f"{API}/chat/messages/{msg['id']}", headers=auth(p["vp"]))
    assert r.status_code == 204


def test_promoting_a_committee_leader_to_vice_president_releases_their_committee(client, club_team):
    club, p = club_team
    pres = auth(p["president"])
    client.put(
        f"{API}/clubs/{club.id}/members/{p['vp'].id}/role",
        headers=pres,
        json={"club_role": "member"},
    )
    r = client.post(
        f"{API}/clubs/{club.id}/committees",
        headers=pres,
        json={"name": "Media", "leader_user_id": p["leader"].id},
    )
    committee_id = r.json()["id"]
    assert _set_role(client, p["president"], club, p["leader"], "vice_president").status_code == 200
    committees = client.get(f"{API}/clubs/{club.id}/committees", headers=pres).json()
    assert next(c for c in committees if c["id"] == committee_id)["leader"] is None
