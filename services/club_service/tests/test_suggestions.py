"""Tests for the suggestion box and the published-certificate notices."""

from services.club_service.models import GlobalRole, Notification
from services.club_service.tests.conftest import auth

URL = "/api/v1/suggestions"
SERVICE_HEADERS = {"X-Service-Key": "test-internal-service-key"}


def send(client, user, **overrides):
    body = {
        "category": "event_idea",
        "title": "A Python workshop for beginners",
        "body": "Many first-year students would love a hands-on Python workshop.",
    }
    body.update(overrides)
    return client.post(URL, headers=auth(user), json=body)


def test_student_sends_and_follows_suggestions(client, make_user):
    student = make_user()
    created = send(client, student, category="new_club", title="نادي الذكاء الاصطناعي")
    assert created.status_code == 201
    assert created.json()["status"] == "new" and created.json()["author"] is None
    mine = client.get(f"{URL}/me", headers=auth(student)).json()
    assert [s["title"] for s in mine] == ["نادي الذكاء الاصطناعي"]
    other = make_user()
    assert client.get(f"{URL}/me", headers=auth(other)).json() == []


def test_validation_and_daily_limit(client, make_user):
    student = make_user()
    assert send(client, student, category="party").status_code == 400
    assert send(client, student, body="short").status_code == 400
    for _ in range(10):
        assert send(client, student).status_code == 201
    limited = send(client, student)
    assert limited.status_code == 409 and limited.json()["reason"] == "too_many_suggestions"
    admin = make_user(role=GlobalRole.ADMIN)
    assert send(client, admin).status_code == 403


def test_admin_reviews_and_the_student_is_notified(client, make_user, session):
    student, admin = make_user(), make_user(role=GlobalRole.ADMIN)
    suggestion = send(client, student, category="site_improvement").json()
    send(client, make_user(), category="interest_team")

    assert client.get(URL, headers=auth(student)).status_code == 403
    page = client.get(URL, headers=auth(admin)).json()
    assert page["total"] == 2 and page["new_count"] == 2
    assert page["items"][-1]["author"]["id"] == student.id
    only = client.get(URL, headers=auth(admin), params={"category": "site_improvement"}).json()
    assert [s["id"] for s in only["items"]] == [suggestion["id"]]

    reviewed = client.patch(
        f"{URL}/{suggestion['id']}",
        headers=auth(admin),
        json={"status": "planned", "admin_note": "Thanks! We'll add dark mode next month."},
    ).json()
    assert reviewed["status"] == "planned" and reviewed["reviewed_at"]
    note = session.query(Notification).filter_by(user_id=student.id).one()
    assert note.kind == "suggestion_update" and "planned" in note.body
    assert client.get(URL, headers=auth(admin)).json()["new_count"] == 1
    assert client.get(URL, headers=auth(admin), params={"status": "planned"}).json()["total"] == 1
    assert (
        client.patch(f"{URL}/999", headers=auth(admin), json={"status": "done"}).status_code == 404
    )


def test_certificate_notices_from_the_attendance_service(client, make_user, session):
    student = make_user()
    url = "/api/v1/internal/notifications/certificates"
    body = {"items": [{"user_id": student.id, "title": "Your certificate is ready", "link": "/x"}]}
    assert client.post(url, json=body).status_code == 403
    assert client.post(url, headers=SERVICE_HEADERS, json=body).json() == {"notified": 1}
    note = session.query(Notification).filter_by(user_id=student.id).one()
    assert note.kind == "certificate_published" and note.link == "/x"
