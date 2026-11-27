"""Tests for membership applications, decisions, member list and committee leader roles."""

from services.club_service.application_questions import APPLICATION_QUESTIONS
from services.club_service.models import ClubRole, GlobalRole, MembershipStatus
from services.club_service.tests.conftest import auth

ANSWERS = {q.key: f"Answer to {q.key}" for q in APPLICATION_QUESTIONS}


def _apply(client, user, club_id, **extra):
    body = {"answers": ANSWERS, "major": "Computer Science", **extra}
    return client.post(f"/api/v1/clubs/{club_id}/applications", headers=auth(user), json=body)


def test_student_applies_and_sees_pending(client, make_user, make_club):
    student = make_user()
    club = make_club()
    response = _apply(client, student, club.id)
    assert response.status_code == 201
    assert response.json()["status"] == "pending"
    mine = client.get("/api/v1/memberships/me", headers=auth(student)).json()
    assert [m["status"] for m in mine] == ["pending"]


def test_only_one_pending_application_per_club(client, make_user, make_club):
    student = make_user()
    club = make_club()
    assert _apply(client, student, club.id).status_code == 201
    duplicate = _apply(client, student, club.id)
    assert duplicate.status_code == 409
    assert "pending" in duplicate.json()["detail"]


def test_member_cannot_apply_again(client, make_user, make_club, add_member):
    student = make_user()
    club = make_club()
    add_member(student, club)
    assert _apply(client, student, club.id).status_code == 409


def test_rejected_student_may_apply_again(client, make_user, make_club, add_member):
    student = make_user()
    club = make_club()
    add_member(student, club, status=MembershipStatus.REJECTED)
    assert _apply(client, student, club.id).status_code == 201


def test_admin_cannot_apply(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    club = make_club()
    assert _apply(client, admin, club.id).status_code == 403


def test_cannot_apply_to_inactive_club(client, make_user, make_club):
    student = make_user()
    club = make_club(is_active=False)
    assert _apply(client, student, club.id).status_code == 400


def test_president_accepts_application_and_member_appears(client, make_user, make_club, add_member):
    president, student = make_user(), make_user(full_name="Noura")
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    application = _apply(client, student, club.id).json()

    pending = client.get(f"/api/v1/clubs/{club.id}/applications", headers=auth(president)).json()
    assert [a["id"] for a in pending] == [application["id"]]

    response = client.patch(
        f"/api/v1/clubs/{club.id}/applications/{application['id']}",
        headers=auth(president),
        json={"decision": "accepted"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "accepted"

    members = client.get(f"/api/v1/clubs/{club.id}/members", headers=auth(president)).json()
    assert [m["user"]["full_name"] for m in members][-1] == "Noura"


def test_application_can_only_be_decided_once(client, make_user, make_club, add_member):
    president, student = make_user(), make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    app_id = _apply(client, student, club.id).json()["id"]
    url = f"/api/v1/clubs/{club.id}/applications/{app_id}"
    assert (
        client.patch(url, headers=auth(president), json={"decision": "rejected"}).status_code == 200
    )
    assert (
        client.patch(url, headers=auth(president), json={"decision": "accepted"}).status_code == 409
    )


def test_committee_leader_reviews_applications(client, make_user, make_club, add_member):
    leader, student = make_user(full_name="Leader"), make_user()
    club = make_club()
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    app_id = _apply(client, student, club.id).json()["id"]

    pending = client.get(f"/api/v1/clubs/{club.id}/applications", headers=auth(leader))
    assert pending.status_code == 200
    assert [a["id"] for a in pending.json()] == [app_id]

    response = client.patch(
        f"/api/v1/clubs/{club.id}/applications/{app_id}",
        headers=auth(leader),
        json={"decision": "rejected"},
    )
    assert response.status_code == 200
    assert response.json()["decided_by"] == {"id": leader.id, "full_name": "Leader"}


def test_committee_leader_still_cannot_manage_members(client, make_user, make_club, add_member):
    leader, member = make_user(), make_user()
    club = make_club()
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    add_member(member, club)
    assert client.get(f"/api/v1/clubs/{club.id}/members", headers=auth(leader)).status_code == 403
    response = client.put(
        f"/api/v1/clubs/{club.id}/members/{member.id}/role",
        headers=auth(leader),
        json={"club_role": "committee_leader"},
    )
    assert response.status_code == 403


def test_ordinary_member_cannot_review_applications(client, make_user, make_club, add_member):
    member = make_user()
    club = make_club()
    add_member(member, club)
    response = client.get(f"/api/v1/clubs/{club.id}/applications", headers=auth(member))
    assert response.status_code == 403


def test_application_from_other_club_returns_404(client, make_user, make_club, add_member):
    president, student = make_user(), make_user()
    own, other = make_club(), make_club()
    add_member(president, own, ClubRole.PRESIDENT)
    app_id = _apply(client, student, other.id).json()["id"]
    response = client.patch(
        f"/api/v1/clubs/{own.id}/applications/{app_id}",
        headers=auth(president),
        json={"decision": "accepted"},
    )
    assert response.status_code == 404


def test_president_assigns_and_removes_committee_leader(client, make_user, make_club, add_member):
    president, member = make_user(), make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    add_member(member, club)
    url = f"/api/v1/clubs/{club.id}/members/{member.id}/role"

    promoted = client.put(url, headers=auth(president), json={"club_role": "committee_leader"})
    assert promoted.status_code == 200
    access = client.get(f"/api/v1/clubs/{club.id}/access", headers=auth(member)).json()
    assert access["can_manage_events"] is True

    demoted = client.put(url, headers=auth(president), json={"club_role": "member"})
    assert demoted.json()["club_role"] == "member"


def test_cannot_make_non_member_a_leader(client, make_user, make_club, add_member):
    president, outsider = make_user(), make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    response = client.put(
        f"/api/v1/clubs/{club.id}/members/{outsider.id}/role",
        headers=auth(president),
        json={"club_role": "committee_leader"},
    )
    assert response.status_code == 404


def test_cannot_change_president_or_assign_president_role(client, make_user, make_club, add_member):
    president = make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    url = f"/api/v1/clubs/{club.id}/members/{president.id}/role"
    assert client.put(url, headers=auth(president), json={"club_role": "member"}).status_code == 400
    assert (
        client.put(url, headers=auth(president), json={"club_role": "president"}).status_code == 400
    )
