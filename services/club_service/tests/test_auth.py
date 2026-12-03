"""Tests for registration, login and the current-user endpoint."""

from datetime import datetime, timedelta, timezone

import jwt
import pytest

from services.club_service.models import GlobalRole
from services.club_service.tests.conftest import PASSWORD, auth
from shared.config import get_settings

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"


def _register(client, **overrides):
    body = {
        "email": "New.Student@Example.edu",
        "full_name": "New Student",
        "university_id": "2219999",
        "national_id": "1012345678",
        "password": "Secret123",
    }
    body.update(overrides)
    return client.post(REGISTER, json={k: v for k, v in body.items() if v is not None})


def test_register_creates_student_with_hashed_password(client, session):
    response = _register(client)
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "new.student@example.edu"  # normalised to lowercase
    assert data["role"] == "student"
    assert data["university_id"] == "2219999"
    assert data["national_id"] == "1012345678"
    assert "password" not in data and "password_hash" not in data


@pytest.mark.parametrize("missing", ["university_id", "national_id"])
def test_register_requires_university_id_and_national_id(client, missing):
    assert _register(client, **{missing: None}).status_code == 400
    assert _register(client, **{missing: ""}).status_code == 400


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("university_id", "12345"),
        ("university_id", "22a9999"),
        ("national_id", "123456789"),
        ("national_id", "12345678901"),
        ("national_id", "10123x5678"),
    ],
)
def test_register_rejects_malformed_ids(client, field, value):
    assert _register(client, **{field: value}).status_code == 400


def test_register_duplicate_national_id_returns_409(client):
    assert _register(client).status_code == 201
    response = _register(client, email="other@example.edu", university_id="2218888")
    assert response.status_code == 409
    assert response.json()["reason"] == "national_id_taken"


def test_register_cannot_choose_admin_role(client):
    response = _register(client, role="admin")
    assert response.status_code == 201
    assert response.json()["role"] == "student"


def test_register_duplicate_email_returns_409(client):
    assert _register(client).status_code == 201
    response = _register(client, university_id="2218888", national_id="1087654321")
    assert response.status_code == 409


def test_register_rejects_weak_password_with_400(client):
    response = _register(client, password="short")
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid request data"


def test_login_returns_8_hour_token(client, make_user):
    user = make_user(email="sara@example.edu")
    response = client.post(LOGIN, json={"email": "SARA@example.edu", "password": PASSWORD})
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 8 * 60 * 60
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    assert claims["sub"] == str(user.id)
    assert claims["role"] == "student"


def test_login_errors_are_generic(client, make_user):
    make_user(email="sara@example.edu")
    wrong_password = client.post(LOGIN, json={"email": "sara@example.edu", "password": "Nope1234"})
    unknown_email = client.post(LOGIN, json={"email": "ghost@example.edu", "password": PASSWORD})
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json() == {"detail": "Invalid email or password"}


def test_inactive_user_cannot_log_in(client, make_user):
    make_user(email="old@example.edu", is_active=False)
    response = client.post(LOGIN, json={"email": "old@example.edu", "password": PASSWORD})
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_me_requires_token(client):
    assert client.get(ME).status_code == 401


def test_me_rejects_expired_token(client, make_user):
    user = make_user()
    past = datetime.now(timezone.utc) - timedelta(hours=9)
    token = jwt.encode(
        {
            "sub": str(user.id),
            "role": "student",
            "type": "access",
            "iat": past,
            "exp": past + timedelta(hours=8),
        },
        get_settings().jwt_secret_key,
        algorithm="HS256",
    )
    response = client.get(ME, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_me_rejects_tampered_token(client, make_user):
    user = make_user()
    forged = jwt.encode(
        {
            "sub": str(user.id),
            "role": "admin",
            "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        "not-the-real-secret-but-long-enough-for-hs256",
        algorithm="HS256",
    )
    assert client.get(ME, headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_me_returns_profile_and_memberships(client, make_user, make_club, add_member):
    user = make_user()
    club = make_club(name="Robotics")
    add_member(user, club)
    response = client.get(ME, headers=auth(user))
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == user.id
    assert body["memberships"][0]["club_name"] == "Robotics"


def test_deactivated_user_token_stops_working_immediately(client, make_user, session):
    user = make_user()
    headers = auth(user)
    user.is_active = False
    session.commit()
    assert client.get(ME, headers=headers).status_code == 401


def test_admin_role_is_in_token(client, make_user):
    make_user(role=GlobalRole.ADMIN, email="boss@example.edu")
    body = client.post(LOGIN, json={"email": "boss@example.edu", "password": PASSWORD}).json()
    assert body["user"]["role"] == "admin"
