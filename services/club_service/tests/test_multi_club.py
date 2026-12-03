"""One student can belong to several clubs, with a different role in each."""

from services.club_service.models import ClubRole, Committee, CommitteeMember, MembershipStatus
from services.club_service.tests.conftest import auth

API = "/api/v1"


def test_a_student_belongs_to_several_clubs_with_a_role_in_each(
    client, make_user, make_club, add_member
):
    sara = make_user(full_name="Sara")
    cs, programming, robots = (
        make_club(name="Computer Science Club"),
        make_club(name="Programming Club"),
        make_club(name="AI & Robot Club"),
    )
    add_member(sara, cs, ClubRole.PRESIDENT)
    add_member(sara, programming, ClubRole.MEMBER)
    add_member(make_user(), programming, ClubRole.PRESIDENT)  # the club has its own president

    # each club resolves her own role there
    roles = {
        club.id: client.get(f"{API}/clubs/{club.id}/access", headers=auth(sara)).json()
        for club in (cs, programming)
    }
    assert roles[cs.id]["club_role"] == "president" and roles[cs.id]["can_manage_club"]
    assert roles[programming.id]["club_role"] == "member"
    assert not roles[programming.id]["can_manage_events"]

    # her profile and her memberships list both clubs
    profile = client.get(f"{API}/profiles/me", headers=auth(sara)).json()
    assert {(c["club_name"], c["club_role"]) for c in profile["clubs"]} == {
        ("Computer Science Club", "president"),
        ("Programming Club", "member"),
    }

    # she can still apply to a third club (one open application per club, not per student)
    applied = client.post(
        f"{API}/clubs/{robots.id}/applications",
        headers=auth(sara),
        json={
            "answers": {
                "why_this_club": "Robots!",
                "contribution": "Python",
                "event_idea": "A robot race",
            },
            "major": "Computer Science",
        },
    )
    assert applied.status_code == 201, applied.text
    mine = client.get(f"{API}/memberships/me", headers=auth(sara)).json()
    assert sorted(m["status"] for m in mine) == ["accepted", "accepted", "pending"]

    # and she sees the chat groups of both clubs she belongs to
    channels = client.get(f"{API}/chat/channels", headers=auth(sara)).json()
    assert {c["club_id"] for c in channels} == {cs.id, programming.id}


def test_only_one_open_membership_per_club(client, make_user, make_club, add_member):
    noura = make_user()
    club = make_club()
    add_member(noura, club, status=MembershipStatus.PENDING)
    again = client.post(
        f"{API}/clubs/{club.id}/applications",
        headers=auth(noura),
        json={"answers": {"why_this_club": "x", "contribution": "y", "event_idea": "z"}},
    )
    assert again.status_code == 409


def test_committee_chat_groups_are_not_named_committee_twice(
    client, session, make_user, make_club, add_member
):
    president = make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    for name in ("Media Committee", "Events"):  # real clubs name them both ways
        committee = Committee(club_id=club.id, name=name, description="")
        session.add(committee)
        session.flush()
        session.add(CommitteeMember(committee_id=committee.id, user_id=president.id))
    session.commit()
    names = [c["name"] for c in client.get(f"{API}/chat/channels", headers=auth(president)).json()]
    assert "Media Committee" in names and "Events committee" in names
    assert not any(n.lower().endswith("committee committee") for n in names)
