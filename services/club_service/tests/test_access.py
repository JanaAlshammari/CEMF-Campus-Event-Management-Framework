"""Tests for club-scoped RBAC resolution and internal service-to-service endpoints."""

import pytest

from services.club_service.models import ClubRole, GlobalRole, MembershipStatus
from services.club_service.tests.conftest import auth

SERVICE_HEADERS = {"X-Service-Key": "test-internal-service-key"}


@pytest.mark.parametrize(
    ("club_role", "status", "events", "club"),
    [
        (ClubRole.PRESIDENT, MembershipStatus.ACCEPTED, True, True),
        (ClubRole.COMMITTEE_LEADER, MembershipStatus.ACCEPTED, True, False),
        (ClubRole.MEMBER, MembershipStatus.ACCEPTED, False, False),
        (ClubRole.MEMBER, MembershipStatus.PENDING, False, False),
    ],
)
def test_access_matrix(client, make_user, make_club, add_member, club_role, status, events, club):
    user = make_user()
    c = make_club()
    add_member(user, c, club_role, status)
    body = client.get(f"/api/v1/clubs/{c.id}/access", headers=auth(user)).json()
    assert body["global_role"] == "student"
    assert body["membership_status"] == status.value
    assert body["can_manage_events"] is events
    assert body["can_manage_club"] is club


def test_pending_applicant_has_no_club_role(client, make_user, make_club, add_member):
    user = make_user()
    club = make_club()
    add_member(user, club, ClubRole.MEMBER, MembershipStatus.PENDING)
    body = client.get(f"/api/v1/clubs/{club.id}/access", headers=auth(user)).json()
    assert body["club_role"] is None


def test_admin_can_manage_any_club(client, make_user, make_club):
    admin = make_user(role=GlobalRole.ADMIN)
    club = make_club()
    body = client.get(f"/api/v1/clubs/{club.id}/access", headers=auth(admin)).json()
    assert body["club_role"] is None
    assert body["can_manage_events"] is True and body["can_manage_club"] is True


def test_access_for_unknown_club_is_404(client, make_user):
    assert client.get("/api/v1/clubs/999/access", headers=auth(make_user())).status_code == 404


def test_internal_endpoints_require_service_key(client, make_user):
    user = make_user()
    url = f"/api/v1/internal/users/{user.id}"
    assert client.get(url).status_code == 403
    assert client.get(url, headers={"X-Service-Key": "wrong"}).status_code == 403
    # a user's JWT is not enough
    assert client.get(url, headers=auth(user)).status_code == 403
    response = client.get(url, headers=SERVICE_HEADERS)
    assert response.status_code == 200
    assert response.json()["id"] == user.id
    assert "password_hash" not in response.json()


def test_internal_user_lookup(client, make_user):
    a, b = make_user(full_name="Ali"), make_user(full_name="Basma")
    url = "/api/v1/internal/users/lookup"
    assert client.post(url, json={"ids": [a.id]}).status_code == 403
    response = client.post(url, headers=SERVICE_HEADERS, json={"ids": [b.id, a.id, 999]})
    assert response.status_code == 200
    assert [u["full_name"] for u in response.json()] == ["Ali", "Basma"]


def test_internal_club_access(client, make_user, make_club, add_member):
    leader = make_user()
    club = make_club()
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    response = client.get(
        f"/api/v1/internal/clubs/{club.id}/access/{leader.id}", headers=SERVICE_HEADERS
    )
    assert response.status_code == 200
    assert response.json()["can_manage_events"] is True
