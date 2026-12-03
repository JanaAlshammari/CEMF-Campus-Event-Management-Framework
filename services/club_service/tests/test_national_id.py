"""Tests for the student's 10-digit National ID (used for volunteering records)."""

import pytest

from services.club_service.models import GlobalRole
from services.club_service.tests.conftest import auth

PROFILES = "/api/v1/profiles"
USERS = "/api/v1/users"


def test_student_adds_and_clears_national_id(client, make_user):
    student = make_user()
    response = client.patch(
        f"{PROFILES}/me", headers=auth(student), json={"national_id": "1098765432"}
    )
    assert response.status_code == 200
    assert response.json()["national_id"] == "1098765432"

    # other fields can be saved without touching it
    response = client.patch(f"{PROFILES}/me", headers=auth(student), json={"major": "CS"})
    assert response.json()["national_id"] == "1098765432"

    response = client.patch(f"{PROFILES}/me", headers=auth(student), json={"national_id": ""})
    assert response.status_code == 200
    assert response.json()["national_id"] is None


@pytest.mark.parametrize("value", ["123456789", "12345678901", "10987654a2", "1098 765432"])
def test_national_id_must_be_ten_digits(client, make_user, value):
    student = make_user()
    response = client.patch(f"{PROFILES}/me", headers=auth(student), json={"national_id": value})
    assert response.status_code == 400


def test_national_id_is_unique(client, make_user):
    first, second = make_user(), make_user()
    client.patch(f"{PROFILES}/me", headers=auth(first), json={"national_id": "1098765432"})
    response = client.patch(
        f"{PROFILES}/me", headers=auth(second), json={"national_id": "1098765432"}
    )
    assert response.status_code == 409
    assert response.json()["reason"] == "national_id_taken"
    # saving your own unchanged ID again is fine
    again = client.patch(f"{PROFILES}/me", headers=auth(first), json={"national_id": "1098765432"})
    assert again.status_code == 200


def test_national_id_is_shown_only_to_the_student_and_admins(client, make_user):
    student = make_user()
    other = make_user()
    admin = make_user(role=GlobalRole.ADMIN)
    client.patch(f"{PROFILES}/me", headers=auth(student), json={"national_id": "1098765432"})

    assert client.get(f"{PROFILES}/{student.id}", headers=auth(other)).json()["national_id"] is None
    as_admin = client.get(f"{PROFILES}/{student.id}", headers=auth(admin)).json()
    assert as_admin["national_id"] == "1098765432"
    assert client.get(f"{USERS}/{student.id}", headers=auth(student)).json()["national_id"] == (
        "1098765432"
    )


def test_admin_sets_national_id_and_searches_by_it(client, make_user):
    admin = make_user(role=GlobalRole.ADMIN)
    created = client.post(
        USERS,
        headers=auth(admin),
        json={
            "email": "new@example.edu",
            "full_name": "New Student",
            "password": "secret123",
            "national_id": "2012345678",
        },
    )
    assert created.status_code == 201
    assert created.json()["national_id"] == "2012345678"

    duplicate = client.post(
        USERS,
        headers=auth(admin),
        json={
            "email": "other@example.edu",
            "full_name": "Other",
            "password": "secret123",
            "national_id": "2012345678",
        },
    )
    assert duplicate.status_code == 409

    found = client.get(f"{USERS}?q=20123", headers=auth(admin)).json()
    assert [u["email"] for u in found["items"]] == ["new@example.edu"]

    user_id = created.json()["id"]
    changed = client.patch(f"{USERS}/{user_id}", headers=auth(admin), json={"national_id": None})
    assert changed.status_code == 200
    assert changed.json()["national_id"] is None
