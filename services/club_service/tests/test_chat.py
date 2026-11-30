"""Tests for club committees and chat groups: who can see, read and post in each channel."""

import pytest

from services.club_service.models import ClubRole, GlobalRole, MembershipStatus
from services.club_service.tests.conftest import auth

API = "/api/v1"


@pytest.fixture
def club_setup(client, make_user, make_club, add_member):
    """A club with a president, two committee leaders, two members, an applicant and an
    outsider; a Media committee (led by `media_lead`, with `alice`) and an Events
    committee (led by `events_lead`, with `bob`)."""
    club = make_club(name="Robotics")
    people = {
        "president": make_user(full_name="Pres"),
        "media_lead": make_user(full_name="Mia Lead"),
        "events_lead": make_user(full_name="Evan Lead"),
        "alice": make_user(full_name="Alice"),
        "bob": make_user(full_name="Bob"),
        "applicant": make_user(full_name="Applicant"),
        "outsider": make_user(full_name="Outsider"),
        "admin": make_user(role=GlobalRole.ADMIN, full_name="Admin"),
    }
    add_member(people["president"], club, ClubRole.PRESIDENT)
    add_member(people["media_lead"], club, ClubRole.COMMITTEE_LEADER)
    add_member(people["events_lead"], club, ClubRole.COMMITTEE_LEADER)
    add_member(people["alice"], club)
    add_member(people["bob"], club)
    add_member(people["applicant"], club, status=MembershipStatus.PENDING)

    pres = auth(people["president"])
    committees = {}
    for name, lead, member in (("Media", "media_lead", "alice"), ("Events", "events_lead", "bob")):
        r = client.post(
            f"{API}/clubs/{club.id}/committees",
            headers=pres,
            json={"name": name, "leader_user_id": people[lead].id},
        )
        assert r.status_code == 201, r.text
        committees[name] = r.json()
        r = client.post(
            f"{API}/clubs/{club.id}/committees/{r.json()['id']}/members",
            headers=pres,
            json={"user_id": people[member].id},
        )
        assert r.status_code == 201, r.text
    return club, people, committees


def _channels(client, user, **params):
    r = client.get(f"{API}/chat/channels", headers=auth(user), params=params)
    assert r.status_code == 200, r.text
    return {c["name"]: c for c in r.json()}


def _post(client, user, channel_id, body="Hello"):
    return client.post(
        f"{API}/chat/channels/{channel_id}/messages", headers=auth(user), json={"body": body}
    )


def _ids(client, user):
    return {name: c["id"] for name, c in _channels(client, user).items()}


# ---------------------------------------------------------------- who sees which channels


def test_each_role_sees_only_its_channels(client, club_setup):
    _, p, _ = club_setup
    assert list(_channels(client, p["alice"])) == ["Club members", "Media committee"]
    assert list(_channels(client, p["bob"])) == ["Club members", "Events committee"]
    assert list(_channels(client, p["media_lead"])) == [
        "Club members",
        "Media committee",
        "Leadership",
    ]
    assert list(_channels(client, p["president"])) == [
        "Club members",
        "Events committee",
        "Media committee",
        "Leadership",
    ]
    assert _channels(client, p["applicant"]) == {}
    assert _channels(client, p["outsider"]) == {}


def test_channel_details_and_member_lists(client, club_setup):
    club, p, _ = club_setup
    channels = _channels(client, p["president"])
    assert channels["Club members"]["member_count"] == 5  # the applicant isn't a member
    assert channels["Leadership"]["member_count"] == 3
    assert channels["Media committee"]["member_count"] == 3  # leader, alice, president
    assert channels["Media committee"]["kind"] == "committee"
    assert channels["Club members"]["club_name"] == "Robotics"

    r = client.get(
        f"{API}/chat/channels/{channels['Media committee']['id']}/members", headers=auth(p["alice"])
    )
    assert r.status_code == 200
    people = r.json()
    assert [m["full_name"] for m in people] == ["Mia Lead", "Pres", "Alice"]
    assert people[0]["is_committee_leader"] is True


def test_students_cannot_open_channels_they_dont_belong_to(client, club_setup):
    _, p, _ = club_setup
    ids = _ids(client, p["president"])
    forbidden = [
        ("alice", "Leadership"),
        ("alice", "Events committee"),
        ("bob", "Media committee"),
        ("media_lead", "Events committee"),
        ("applicant", "Club members"),
        ("outsider", "Club members"),
    ]
    for who, name in forbidden:
        user, cid = p[who], ids[name]
        assert client.get(f"{API}/chat/channels/{cid}", headers=auth(user)).status_code == 403
        r = client.get(f"{API}/chat/channels/{cid}/messages", headers=auth(user))
        assert r.status_code == 403, (who, name)
        assert _post(client, user, cid).status_code == 403, (who, name)
        r = client.get(f"{API}/chat/channels/{cid}/members", headers=auth(user))
        assert r.status_code == 403
        r = client.post(f"{API}/chat/channels/{cid}/read", headers=auth(user))
        assert r.status_code == 403
    assert client.get(f"{API}/chat/channels/999999", headers=auth(p["alice"])).status_code == 404


def test_club_filter_requires_membership(client, club_setup, make_club):
    club, p, _ = club_setup
    r = client.get(f"{API}/chat/channels", headers=auth(p["outsider"]), params={"club_id": club.id})
    assert r.status_code == 403
    assert len(_channels(client, p["alice"], club_id=club.id)) == 2
    other = make_club()
    assert _channels(client, p["alice"]) == _channels(client, p["alice"], club_id=club.id)
    r = client.get(f"{API}/chat/channels", headers=auth(p["alice"]), params={"club_id": other.id})
    assert r.status_code == 403


def test_admins_read_and_moderate_but_do_not_post(client, club_setup):
    club, p, _ = club_setup
    assert _channels(client, p["admin"]) == {}  # admins aren't in any club
    channels = _channels(client, p["admin"], club_id=club.id)
    assert len(channels) == 4
    assert all(c["can_post"] is False for c in channels.values())

    leadership = channels["Leadership"]["id"]
    msg = _post(client, p["president"], leadership).json()
    r = client.get(f"{API}/chat/channels/{leadership}/messages", headers=auth(p["admin"]))
    assert r.status_code == 200 and r.json()["items"][0]["can_delete"] is True
    assert _post(client, p["admin"], leadership).status_code == 403
    r = client.delete(f"{API}/chat/messages/{msg['id']}", headers=auth(p["admin"]))
    assert r.status_code == 204


# ---------------------------------------------------------------- access follows the roles


def test_leaving_a_committee_removes_access_at_once(client, club_setup):
    club, p, committees = club_setup
    media = committees["Media"]["id"]
    cid = _ids(client, p["alice"])["Media committee"]
    assert _post(client, p["alice"], cid).status_code == 201

    # the committee leader removes alice
    r = client.delete(
        f"{API}/clubs/{club.id}/committees/{media}/members/{p['alice'].id}",
        headers=auth(p["media_lead"]),
    )
    assert r.status_code == 204
    assert _post(client, p["alice"], cid).status_code == 403
    assert (
        client.get(f"{API}/chat/channels/{cid}/messages", headers=auth(p["alice"])).status_code
        == 403
    )
    assert list(_channels(client, p["alice"])) == ["Club members"]


def test_losing_the_leader_role_removes_leadership_and_committee_access(client, club_setup):
    club, p, committees = club_setup
    ids = _ids(client, p["media_lead"])
    r = client.put(
        f"{API}/clubs/{club.id}/members/{p['media_lead'].id}/role",
        headers=auth(p["president"]),
        json={"club_role": "member"},
    )
    assert r.status_code == 200, r.text
    assert _post(client, p["media_lead"], ids["Leadership"]).status_code == 403
    assert _post(client, p["media_lead"], ids["Media committee"]).status_code == 403
    assert list(_channels(client, p["media_lead"])) == ["Club members"]
    r = client.get(f"{API}/clubs/{club.id}/committees", headers=auth(p["president"]))
    media = next(c for c in r.json() if c["name"] == "Media")
    assert media["leader"] is None  # the leadership was released


def test_inactive_club_chats_are_read_only(client, club_setup, session):
    club, p, _ = club_setup
    cid = _ids(client, p["alice"])["Club members"]
    assert _post(client, p["alice"], cid).status_code == 201
    club.is_active = False
    session.merge(club)
    session.commit()
    channels = _channels(client, p["alice"])
    assert channels["Club members"]["can_post"] is False
    assert channels["Club members"]["club_is_active"] is False
    r = _post(client, p["alice"], cid)
    assert r.status_code == 409 and r.json()["reason"] == "club_inactive"
    r = client.get(f"{API}/chat/channels/{cid}/messages", headers=auth(p["alice"]))
    assert r.status_code == 200 and len(r.json()["items"]) == 1


# ---------------------------------------------------------------- messages


def test_messages_are_paged_oldest_first_and_polled(client, club_setup):
    _, p, _ = club_setup
    cid = _ids(client, p["alice"])["Club members"]
    sent = [_post(client, p["alice"], cid, f"m{i}").json()["id"] for i in range(5)]

    url = f"{API}/chat/channels/{cid}/messages"
    page = client.get(url, headers=auth(p["bob"]), params={"limit": 3}).json()
    assert [m["body"] for m in page["items"]] == ["m2", "m3", "m4"] and page["has_more"]
    older = client.get(
        url, headers=auth(p["bob"]), params={"limit": 3, "before_id": sent[2]}
    ).json()
    assert [m["body"] for m in older["items"]] == ["m0", "m1"] and not older["has_more"]
    new = client.get(url, headers=auth(p["bob"]), params={"after_id": sent[3]}).json()
    assert [m["body"] for m in new["items"]] == ["m4"] and not new["has_more"]

    m = page["items"][-1]
    assert m["author"] == {"id": p["alice"].id, "full_name": "Alice", "club_role": "member"}
    assert (m["is_mine"], m["can_edit"], m["can_delete"]) == (False, False, False)


def test_message_validation(client, club_setup):
    _, p, _ = club_setup
    cid = _ids(client, p["alice"])["Club members"]
    assert _post(client, p["alice"], cid, "   ").status_code == 400
    assert _post(client, p["alice"], cid, "x" * 2001).status_code == 400
    assert _post(client, p["alice"], cid, "  trimmed  ").json()["body"] == "trimmed"


def test_only_authors_edit_and_president_moderates(client, club_setup):
    _, p, _ = club_setup
    cid = _ids(client, p["alice"])["Club members"]
    msg = _post(client, p["alice"], cid, "Typo").json()
    assert (msg["is_mine"], msg["can_edit"], msg["can_delete"]) == (True, True, True)

    r = client.patch(f"{API}/chat/messages/{msg['id']}", headers=auth(p["bob"]), json={"body": "x"})
    assert r.status_code == 403
    r = client.patch(
        f"{API}/chat/messages/{msg['id']}", headers=auth(p["alice"]), json={"body": "Fixed"}
    )
    assert r.status_code == 200 and r.json()["body"] == "Fixed" and r.json()["edited_at"]

    assert (
        client.delete(f"{API}/chat/messages/{msg['id']}", headers=auth(p["bob"])).status_code == 403
    )
    r = client.delete(f"{API}/chat/messages/{msg['id']}", headers=auth(p["media_lead"]))
    assert r.status_code == 403  # committee leaders don't moderate the members channel
    r = client.delete(f"{API}/chat/messages/{msg['id']}", headers=auth(p["president"]))
    assert r.status_code == 204
    assert (
        client.delete(f"{API}/chat/messages/{msg['id']}", headers=auth(p["alice"])).status_code
        == 404
    )


def test_outsiders_cannot_touch_messages_by_id(client, club_setup):
    _, p, _ = club_setup
    leadership = _ids(client, p["president"])["Leadership"]
    msg = _post(client, p["president"], leadership).json()
    for who in ("alice", "outsider"):
        r = client.patch(
            f"{API}/chat/messages/{msg['id']}", headers=auth(p[who]), json={"body": "x"}
        )
        assert r.status_code == 403
        assert (
            client.delete(f"{API}/chat/messages/{msg['id']}", headers=auth(p[who])).status_code
            == 403
        )


# ---------------------------------------------------------------- unread counts


def test_unread_counts_and_mark_read(client, club_setup):
    _, p, _ = club_setup
    ids = _ids(client, p["president"])
    _post(client, p["alice"], ids["Club members"], "one")
    last = _post(client, p["bob"], ids["Club members"], "two").json()
    _post(client, p["president"], ids["Leadership"], "leaders only")

    alice = _channels(client, p["alice"])
    assert alice["Club members"]["unread_count"] == 1  # her own message is read
    assert alice["Club members"]["last_message"]["body"] == "two"
    assert alice["Club members"]["last_message"]["author_name"] == "Bob"
    r = client.get(f"{API}/chat/unread-count", headers=auth(p["alice"]))
    assert r.json() == {"unread_count": 1}  # the leadership message doesn't count for her
    r = client.get(f"{API}/chat/unread-count", headers=auth(p["media_lead"]))
    assert r.json() == {"unread_count": 3}

    r = client.post(f"{API}/chat/channels/{ids['Club members']}/read", headers=auth(p["alice"]))
    assert r.status_code == 200
    assert r.json() == {
        "channel_id": ids["Club members"],
        "last_read_message_id": last["id"],
        "unread_count": 0,
    }
    # marking an older message never moves the position back
    r = client.post(
        f"{API}/chat/channels/{ids['Club members']}/read",
        headers=auth(p["alice"]),
        json={"message_id": 1},
    )
    assert r.json()["last_read_message_id"] == last["id"]
    assert (
        client.get(f"{API}/chat/unread-count", headers=auth(p["alice"])).json()["unread_count"] == 0
    )


# ---------------------------------------------------------------- committees


def test_committee_list_for_members(client, club_setup):
    club, p, _ = club_setup
    r = client.get(f"{API}/clubs/{club.id}/committees", headers=auth(p["alice"]))
    assert r.status_code == 200
    by_name = {c["name"]: c for c in r.json()}
    assert list(by_name) == ["Events", "Media"]
    assert by_name["Media"]["is_member"] is True and by_name["Media"]["channel_id"]
    assert by_name["Events"]["is_member"] is False and by_name["Events"]["channel_id"] is None
    assert by_name["Media"]["leader"]["full_name"] == "Mia Lead"
    assert by_name["Media"]["member_count"] == 1
    assert by_name["Media"]["can_manage"] is False

    lead = client.get(f"{API}/clubs/{club.id}/committees", headers=auth(p["media_lead"])).json()
    flags = {c["name"]: c["can_manage_members"] for c in lead}
    assert flags == {"Events": False, "Media": True}
    for who in ("applicant", "outsider"):
        r = client.get(f"{API}/clubs/{club.id}/committees", headers=auth(p[who]))
        assert r.status_code == 403


def test_only_the_president_and_admins_set_up_committees(client, club_setup):
    club, p, committees = club_setup
    url = f"{API}/clubs/{club.id}/committees"
    for who in ("media_lead", "alice", "outsider"):
        assert client.post(url, headers=auth(p[who]), json={"name": "PR"}).status_code == 403
        r = client.delete(f"{url}/{committees['Media']['id']}", headers=auth(p[who]))
        assert r.status_code == 403
    r = client.post(url, headers=auth(p["admin"]), json={"name": "PR", "description": "Outreach"})
    assert r.status_code == 201 and r.json()["leader"] is None


def test_committee_rules(client, club_setup):
    club, p, committees = club_setup
    url = f"{API}/clubs/{club.id}/committees"
    pres = auth(p["president"])
    r = client.post(url, headers=pres, json={"name": "media"})
    assert r.status_code == 409 and r.json()["reason"] == "committee_exists"
    r = client.post(url, headers=pres, json={"name": "PR", "leader_user_id": p["alice"].id})
    assert r.status_code == 400 and r.json()["reason"] == "not_committee_leader"
    r = client.post(url, headers=pres, json={"name": "PR", "leader_user_id": p["outsider"].id})
    assert r.status_code == 400 and r.json()["reason"] == "not_a_member"
    assert client.post(url, headers=pres, json={"name": "x"}).status_code == 400

    media = committees["Media"]["id"]
    r = client.patch(f"{url}/{media}", headers=pres, json={"name": "Events"})
    assert r.status_code == 409
    r = client.patch(f"{url}/{media}", headers=pres, json={"name": "Media & Design"})
    assert r.status_code == 200 and r.json()["name"] == "Media & Design"
    names = _channels(client, p["alice"])
    assert "Media & Design committee" in names
    r = client.patch(f"{url}/{media}", headers=pres, json={"leader_user_id": None})
    assert r.status_code == 200 and r.json()["leader"] is None


def test_committee_members_are_managed_by_the_president_and_its_leader(client, club_setup):
    club, p, committees = club_setup
    media = f"{API}/clubs/{club.id}/committees/{committees['Media']['id']}/members"
    events = f"{API}/clubs/{club.id}/committees/{committees['Events']['id']}/members"
    lead = auth(p["media_lead"])

    r = client.post(media, headers=lead, json={"user_id": p["bob"].id})
    assert r.status_code == 201
    assert [m["full_name"] for m in r.json()] == ["Mia Lead", "Alice", "Bob"]
    assert "Media committee" in _channels(client, p["bob"])

    assert client.post(events, headers=lead, json={"user_id": p["alice"].id}).status_code == 403
    assert (
        client.post(media, headers=auth(p["alice"]), json={"user_id": p["bob"].id}).status_code
        == 403
    )
    r = client.post(media, headers=lead, json={"user_id": p["bob"].id})
    assert r.status_code == 409 and r.json()["reason"] == "already_in_committee"
    r = client.post(media, headers=lead, json={"user_id": p["media_lead"].id})
    assert r.status_code == 409
    r = client.post(media, headers=lead, json={"user_id": p["applicant"].id})
    assert r.status_code == 400 and r.json()["reason"] == "not_a_member"

    # alice can't remove bob, but can leave herself
    assert client.delete(f"{media}/{p['bob'].id}", headers=auth(p["alice"])).status_code == 403
    assert client.delete(f"{media}/{p['alice'].id}", headers=auth(p["alice"])).status_code == 204
    assert client.delete(f"{media}/{p['alice'].id}", headers=lead).status_code == 404


def test_committee_candidates_for_its_managers(client, club_setup):
    club, p, committees = club_setup
    url = f"{API}/clubs/{club.id}/committees/{committees['Media']['id']}/candidates"
    r = client.get(url, headers=auth(p["media_lead"]))
    assert r.status_code == 200
    # everyone accepted except the leader and alice (already in); not the applicant
    assert [m["full_name"] for m in r.json()] == ["Bob", "Evan Lead", "Pres"]
    assert client.get(url, headers=auth(p["events_lead"])).status_code == 403
    assert client.get(url, headers=auth(p["alice"])).status_code == 403
    assert client.get(url, headers=auth(p["admin"])).status_code == 200


def test_new_leader_is_not_listed_twice(client, club_setup):
    club, p, committees = club_setup
    events = committees["Events"]["id"]
    url = f"{API}/clubs/{club.id}/committees/{events}"
    pres = auth(p["president"])
    # bob is an Events member; promote him and make him the leader
    client.put(
        f"{API}/clubs/{club.id}/members/{p['bob'].id}/role",
        headers=pres,
        json={"club_role": "committee_leader"},
    )
    r = client.patch(url, headers=pres, json={"leader_user_id": p["bob"].id})
    assert r.status_code == 200 and r.json()["member_count"] == 0
    people = client.get(f"{url}/members", headers=pres).json()
    assert [(m["full_name"], m["is_leader"]) for m in people] == [("Bob", True)]
    assert list(_channels(client, p["events_lead"])) == ["Club members", "Leadership"]


def test_deleting_a_committee_deletes_its_chat(client, club_setup):
    club, p, committees = club_setup
    cid = _ids(client, p["alice"])["Media committee"]
    _post(client, p["alice"], cid)
    r = client.delete(
        f"{API}/clubs/{club.id}/committees/{committees['Media']['id']}",
        headers=auth(p["president"]),
    )
    assert r.status_code == 204
    assert (
        client.get(f"{API}/chat/channels/{cid}/messages", headers=auth(p["alice"])).status_code
        == 404
    )
    assert list(_channels(client, p["alice"])) == ["Club members"]
