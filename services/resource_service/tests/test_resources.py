"""Tests for resource management, search and availability."""

from services.resource_service.tests.conftest import ADMIN_ID, STUDENT_ID, at, booking_body
from shared.testing import SERVICE_KEY_HEADERS, bearer

RESOURCES = "/api/v1/resources"
ADMIN = bearer(ADMIN_ID, "admin")
STUDENT = bearer(STUDENT_ID)


def test_admin_creates_resource(client):
    response = client.post(
        RESOURCES,
        headers=ADMIN,
        json={"name": "Main Hall", "resource_type": "hall", "location": "B1", "capacity": 300},
    )
    assert response.status_code == 201
    assert response.json()["capacity"] == 300


def test_student_cannot_manage_resources(client, make_resource):
    resource = make_resource()
    body = {"name": "X Lab", "resource_type": "lab"}
    assert client.post(RESOURCES, headers=STUDENT, json=body).status_code == 403
    assert client.patch(f"{RESOURCES}/{resource.id}", headers=STUDENT, json=body).status_code == 403
    assert client.delete(f"{RESOURCES}/{resource.id}", headers=STUDENT).status_code == 403


def test_resources_require_login(client):
    assert client.get(RESOURCES).status_code == 401


def test_duplicate_name_is_rejected(client, make_resource):
    make_resource(name="Lab 1")
    response = client.post(RESOURCES, headers=ADMIN, json={"name": "lab 1", "resource_type": "lab"})
    assert response.status_code == 409


def test_invalid_capacity_is_400(client):
    body = {"name": "Tiny", "resource_type": "room", "capacity": 0}
    assert client.post(RESOURCES, headers=ADMIN, json=body).status_code == 400


def test_admin_edits_and_clears_capacity(client, make_resource):
    resource = make_resource(capacity=40)
    response = client.patch(
        f"{RESOURCES}/{resource.id}", headers=ADMIN, json={"location": "C2", "capacity": None}
    )
    assert response.status_code == 200
    assert response.json()["location"] == "C2"
    assert response.json()["capacity"] is None


def test_search_and_filters(client, make_resource):
    make_resource(name="Projector A", resource_type="equipment", capacity=None)
    make_resource(name="Seminar Room", capacity=30)
    make_resource(name="Auditorium", resource_type="hall", capacity=400)
    by_type = client.get(RESOURCES, params={"resource_type": "equipment"}, headers=STUDENT).json()
    assert [r["name"] for r in by_type["items"]] == ["Projector A"]
    big = client.get(RESOURCES, params={"min_capacity": 100}, headers=STUDENT).json()
    assert [r["name"] for r in big["items"]] == ["Auditorium"]
    text = client.get(RESOURCES, params={"q": "seminar"}, headers=STUDENT).json()
    assert text["total"] == 1


def test_remove_deactivates_and_hides(client, make_resource):
    resource = make_resource()
    assert client.delete(f"{RESOURCES}/{resource.id}", headers=ADMIN).status_code == 204
    assert client.get(RESOURCES, headers=STUDENT).json()["total"] == 0
    assert client.get(f"{RESOURCES}/{resource.id}", headers=STUDENT).status_code == 404
    admin_view = client.get(RESOURCES, params={"include_inactive": True}, headers=ADMIN).json()
    assert admin_view["items"][0]["is_active"] is False


def test_cannot_remove_resource_with_upcoming_bookings(client, make_resource):
    resource = make_resource()
    client.post(
        "/api/v1/internal/bookings",
        headers=SERVICE_KEY_HEADERS,
        json=booking_body(resource.id, 1, 2),
    )
    assert client.delete(f"{RESOURCES}/{resource.id}", headers=ADMIN).status_code == 409


def test_availability_lists_busy_slots(client, make_resource):
    resource = make_resource()
    client.post(
        "/api/v1/internal/bookings",
        headers=SERVICE_KEY_HEADERS,
        json=booking_body(resource.id, 2, 4),
    )
    url = f"{RESOURCES}/{resource.id}/availability"

    busy = client.get(
        url,
        headers=STUDENT,
        params={"start_time": at(0).isoformat(), "end_time": at(8).isoformat()},
    )
    assert busy.status_code == 200
    assert busy.json()["is_available"] is False
    assert len(busy.json()["busy"]) == 1

    free = client.get(
        url,
        headers=STUDENT,
        params={"start_time": at(4).isoformat(), "end_time": at(6).isoformat()},
    )
    assert free.json()["is_available"] is True  # back-to-back is fine


def test_available_window_filter(client, make_resource):
    booked, free = make_resource(name="A Room"), make_resource(name="B Room")
    client.post(
        "/api/v1/internal/bookings", headers=SERVICE_KEY_HEADERS, json=booking_body(booked.id, 1, 3)
    )
    params = {"available_from": at(2).isoformat(), "available_to": at(5).isoformat()}
    names = [
        r["name"] for r in client.get(RESOURCES, params=params, headers=STUDENT).json()["items"]
    ]
    assert names == [free.name]


def test_window_validation(client, make_resource):
    resource = make_resource()
    url = f"{RESOURCES}/{resource.id}/availability"
    reversed_window = {"start_time": at(5).isoformat(), "end_time": at(1).isoformat()}
    naive = {"start_time": "2030-01-01T10:00:00", "end_time": "2030-01-01T12:00:00"}
    half = {"available_from": at(1).isoformat()}
    assert client.get(url, params=reversed_window, headers=STUDENT).status_code == 400
    assert client.get(url, params=naive, headers=STUDENT).status_code == 400
    assert client.get(RESOURCES, params=half, headers=STUDENT).status_code == 400
