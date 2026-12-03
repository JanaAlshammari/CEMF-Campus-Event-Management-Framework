"""Tests for the club's application window (registration_start / registration_end) and for
National IDs staying hidden from club officers."""

from datetime import datetime, timedelta, timezone

import pytest

from services.club_service.application_questions import APPLICATION_QUESTIONS
from services.club_service.models import ClubRole, GlobalRole, MembershipStatus
from services.club_service.tests.conftest import auth

CLUBS = "/api/v1/clubs"
ANSWERS = {q.key: f"Answer to {q.key}" for q in APPLICATION_QUESTIONS}


def iso(days: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def set_window(client, actor, club, start, end):
    return client.patch(
        f"{CLUBS}/{club.id}",
        headers=auth(actor),
        json={"registration_start": start, "registration_end": end},
    )


def apply(client, student, club):
    return client.post(
        f"{CLUBS}/{club.id}/applications",
        headers=auth(student),
        json={"answers": ANSWERS, "major": "CS"},
    )


@pytest.mark.parametrize("role", [ClubRole.PRESIDENT, ClubRole.VICE_PRESIDENT])
def test_president_and_vice_president_set_the_window(
    client, make_user, make_club, add_member, role
):
    club = make_club()
    officer = make_user()
    add_member(officer, club, role)
    response = set_window(client, officer, club, iso(-1), iso(6))
    assert response.status_code == 200
    body = response.json()
    assert body["applications_open"] is True and body["applications_status"] == "open"
    assert body["registration_end"] is not None


def test_committee_leaders_and_members_cannot_set_the_window(
    client, make_user, make_club, add_member
):
    club = make_club()
    leader, member = make_user(), make_user()
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    add_member(member, club)
    assert set_window(client, leader, club, iso(-1), iso(6)).status_code == 403
    assert set_window(client, member, club, iso(-1), iso(6)).status_code == 403


def test_window_must_end_after_it_starts(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    club = make_club()
    assert set_window(client, admin, club, iso(5), iso(1)).status_code == 400
    # an end before the stored start is caught too
    set_window(client, admin, club, iso(5), None)
    response = client.patch(
        f"{CLUBS}/{club.id}", headers=auth(admin), json={"registration_end": iso(2)}
    )
    assert response.status_code == 400 and response.json()["reason"] == "registration_window"


def test_applications_blocked_before_and_after_the_window(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    student = make_user()
    club = make_club()

    set_window(client, admin, club, iso(2), iso(9))
    listed = client.get(f"{CLUBS}/{club.id}", headers=auth(student)).json()
    assert listed["applications_status"] == "not_open_yet" and not listed["applications_open"]
    form = client.get(f"{CLUBS}/{club.id}/application-form", headers=auth(student)).json()
    assert form["can_apply"] is False and form["blocked_reason"] == "applications_not_open"
    early = apply(client, student, club)
    assert early.status_code == 409 and early.json()["reason"] == "applications_not_open"

    set_window(client, admin, club, iso(-9), iso(-2))
    form = client.get(f"{CLUBS}/{club.id}/application-form", headers=auth(student)).json()
    assert form["blocked_reason"] == "applications_closed" and form["registration_end"]
    late = apply(client, student, club)
    assert late.status_code == 409 and late.json()["reason"] == "applications_closed"

    # inside the window, and with no window at all, applications are accepted
    set_window(client, admin, club, iso(-1), iso(1))
    assert apply(client, student, club).status_code == 201
    other = make_user()
    set_window(client, admin, club, None, None)
    assert client.get(f"{CLUBS}/{club.id}", headers=auth(other)).json()["applications_open"]
    assert apply(client, other, club).status_code == 201


def test_pending_applications_can_still_be_reviewed_after_the_window(
    client, make_user, make_club, add_member
):
    admin = make_user(role=GlobalRole.ADMIN)
    president, student = make_user(), make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    application = apply(client, student, club).json()
    set_window(client, admin, club, iso(-9), iso(-2))
    decided = client.patch(
        f"{CLUBS}/{club.id}/applications/{application['id']}",
        headers=auth(president),
        json={"decision": "accepted"},
    )
    assert decided.status_code == 200


def test_admin_creates_a_club_with_a_window(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN)
    response = client.post(
        CLUBS,
        headers=auth(admin),
        json={"name": "Chess Club", "registration_start": iso(1), "registration_end": iso(8)},
    )
    assert response.status_code == 201
    assert response.json()["applications_status"] == "not_open_yet"


# ---------------------------------------------------------------- National ID privacy


@pytest.mark.parametrize(
    "role", [ClubRole.PRESIDENT, ClubRole.VICE_PRESIDENT, ClubRole.COMMITTEE_LEADER]
)
def test_club_officers_never_see_national_ids(client, make_user, make_club, add_member, role):
    club = make_club()
    officer, student = make_user(), make_user()
    add_member(officer, club, role)
    add_member(student, club, status=MembershipStatus.PENDING)
    client.patch("/api/v1/profiles/me", headers=auth(student), json={"national_id": "1098765432"})

    profile = client.get(f"/api/v1/profiles/{student.id}", headers=auth(officer)).json()
    assert profile["national_id"] is None and profile["university_id"] is None
    for url in (
        f"{CLUBS}/{club.id}/applications",
        f"{CLUBS}/{club.id}/members",
    ):
        response = client.get(url, headers=auth(officer))
        assert "1098765432" not in response.text, url
