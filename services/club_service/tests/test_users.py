"""Tests for admin user management."""

from services.club_service.models import GlobalRole
from services.club_service.tests.conftest import PASSWORD, auth

USERS = "/api/v1/users"


def test_only_admin_can_list_users(client, make_user):
    student = make_user()
    admin = make_user(role=GlobalRole.ADMIN)
    assert client.get(USERS, headers=auth(student)).status_code == 403
    response = client.get(USERS, headers=auth(admin))
    assert response.status_code == 200
    assert response.json()["total"] == 2


def test_admin_searches_users(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN, full_name="Admin")
    make_user(full_name="Noura Alshammari")
    make_user(full_name="Omar Alharbi")
    response = client.get(USERS, params={"q": "noura"}, headers=auth(admin))
    assert [u["full_name"] for u in response.json()["items"]] == ["Noura Alshammari"]


def test_admin_creates_admin_user(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN)
    response = client.post(
        USERS,
        headers=auth(admin),
        json={
            "email": "it@example.edu",
            "full_name": "IT Staff",
            "password": "Secret123",
            "role": "admin",
        },
    )
    assert response.status_code == 201
    assert response.json()["role"] == "admin"


def test_admin_deactivates_user_and_they_cannot_log_in(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN)
    student = make_user(email="s@example.edu")
    response = client.patch(f"{USERS}/{student.id}", headers=auth(admin), json={"is_active": False})
    assert response.status_code == 200
    assert response.json()["is_active"] is False
    login = client.post("/api/v1/auth/login", json={"email": "s@example.edu", "password": PASSWORD})
    assert login.status_code == 401


def test_admin_cannot_deactivate_or_demote_self(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN)
    url = f"{USERS}/{admin.id}"
    assert client.patch(url, headers=auth(admin), json={"is_active": False}).status_code == 400
    assert client.patch(url, headers=auth(admin), json={"role": "student"}).status_code == 400


def test_user_can_read_self_but_not_others(client, make_user):
    a, b = make_user(), make_user()
    assert client.get(f"{USERS}/{a.id}", headers=auth(a)).status_code == 200
    assert client.get(f"{USERS}/{b.id}", headers=auth(a)).status_code == 403


def test_unknown_user_returns_404(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN)
    assert client.get(f"{USERS}/9999", headers=auth(admin)).status_code == 404
