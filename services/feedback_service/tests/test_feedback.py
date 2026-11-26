"""Tests for surveys, single post-event submissions by attendees, and reports."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from services.feedback_service.database import db
from services.feedback_service.schemas.surveys import ResponseCreate
from services.feedback_service.services.surveys import submit as submit_service
from services.feedback_service.tests.conftest import (
    ABSENT,
    ADMIN,
    ATTENDEE_IDS,
    ATTENDEES,
    CANCELLED,
    DRAFT,
    ENDED,
    LEADER,
    OTHER_LEADER,
    UPCOMING,
    FakeAttendanceGateway,
    FakeEventGateway,
    create_survey,
    submit,
)
from shared.auth import CurrentUser, GlobalRole
from shared.errors import ConflictError

QUESTIONS = [
    {"text": "How useful was the content?", "type": "rating", "required": True},
    {"text": "What should we improve?", "type": "text"},
]


# ------------------------------------------------------------------ surveys


def test_leader_creates_survey_with_extra_questions(client):
    response = create_survey(client, questions=QUESTIONS)
    assert response.status_code == 201
    body = response.json()
    assert [q["id"] for q in body["questions"]] == ["q1", "q2"]
    assert body["is_open"] is True
    assert body["club_name"] == "Computer Science Club"
    assert body["response_count"] == 0


def test_survey_rules(client):
    student_try = client.post("/api/v1/surveys", headers=ATTENDEES[0], json={"event_id": ENDED})
    assert student_try.status_code == 403
    other = client.post("/api/v1/surveys", headers=OTHER_LEADER, json={"event_id": ENDED})
    assert other.status_code == 403
    assert create_survey(client).status_code == 201
    duplicate = create_survey(client)
    assert duplicate.status_code == 409 and duplicate.json()["reason"] == "survey_exists"
    assert create_survey(client, CANCELLED).json()["reason"] == "event_cancelled"


def test_too_many_questions_is_400(client):
    many = [{"text": f"Question {i}?"} for i in range(11)]
    assert create_survey(client, questions=many).status_code == 400


def test_students_see_survey_but_not_for_drafts(client):
    create_survey(client)
    create_survey(client, DRAFT)
    assert client.get(f"/api/v1/events/{ENDED}/survey", headers=ATTENDEES[0]).status_code == 200
    assert client.get(f"/api/v1/events/{DRAFT}/survey", headers=ATTENDEES[0]).status_code == 404
    missing = client.get(f"/api/v1/events/{UPCOMING}/survey", headers=ATTENDEES[0])
    assert missing.status_code == 404 and missing.json()["reason"] == "no_survey"


def test_questions_locked_after_first_response_but_can_close(client):
    create_survey(client, questions=QUESTIONS)
    url = f"/api/v1/events/{ENDED}/survey"
    assert client.patch(url, headers=LEADER, json={"title": "Renamed survey"}).status_code == 200
    submit(client, ATTENDEES[0], answers={"q1": 4})
    locked = client.patch(url, headers=LEADER, json={"questions": []})
    assert locked.status_code == 409 and locked.json()["reason"] == "has_responses"
    closed = client.patch(url, headers=LEADER, json={"is_open": False})
    assert closed.status_code == 200 and closed.json()["is_open"] is False


# ------------------------------------------------------------------ submissions


def test_attendee_submits_once_after_event(client):
    create_survey(client)
    first = submit(client, ATTENDEES[0], rating=4, comment="Great talk!")
    assert first.status_code == 201
    assert first.json()["rating"] == 4
    again = submit(client, ATTENDEES[0], rating=1)
    assert again.status_code == 409 and again.json()["reason"] == "already_submitted"


@pytest.mark.parametrize(
    ("headers", "event_id", "status", "reason"),
    [
        (ABSENT, ENDED, 403, "not_attended"),
        (ATTENDEES[0], UPCOMING, 400, "event_not_ended"),
        (ADMIN, ENDED, 403, "not_a_student"),
        (LEADER, ENDED, 403, "not_attended"),  # organisers who didn't check in aren't attendees
    ],
)
def test_submission_restrictions(client, headers, event_id, status, reason):
    create_survey(client, event_id)
    response = submit(client, headers, event_id=event_id)
    assert response.status_code == status
    assert response.json()["reason"] == reason


def test_missing_survey(client):
    assert submit(client, ATTENDEES[0]).json()["reason"] == "no_survey"


def test_closed_survey_rejects(client):
    create_survey(client)
    client.patch(f"/api/v1/events/{ENDED}/survey", headers=LEADER, json={"is_open": False})
    assert submit(client, ATTENDEES[0]).json()["reason"] == "survey_closed"


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        ({"answers": {"q9": 3}}, "Unknown question"),
        ({"answers": {"q1": 7}}, "rating from 1 to 5"),
        ({"answers": {"q1": "great"}}, "rating from 1 to 5"),
        ({"answers": {"q2": "only text"}}, "Please answer"),  # q1 is required
    ],
)
def test_answer_validation(client, payload, fragment):
    create_survey(client, questions=QUESTIONS)
    response = submit(client, ATTENDEES[0], **payload)
    assert response.status_code == 400
    assert fragment in response.json()["detail"]


def test_rating_must_be_1_to_5(client):
    create_survey(client)
    assert submit(client, ATTENDEES[0], rating=6).status_code == 400
    assert submit(client, ATTENDEES[0], rating=0).status_code == 400


def test_eligibility_reasons(client):
    url = f"/api/v1/events/{ENDED}/survey/eligibility"
    assert client.get(url, headers=ATTENDEES[0]).json()["reason"] == "no_survey"
    create_survey(client)
    ok = client.get(url, headers=ATTENDEES[0]).json()
    assert ok["can_submit"] is True and ok["reason"] is None
    assert client.get(url, headers=ABSENT).json()["reason"] == "not_attended"
    submit(client, ATTENDEES[0], rating=3)
    done = client.get(url, headers=ATTENDEES[0]).json()
    assert done["reason"] == "already_submitted" and done["response"]["rating"] == 3


def test_simultaneous_double_submit_saves_once(client):
    create_survey(client)
    user = CurrentUser(
        id=ATTENDEE_IDS[0],
        email="",
        role=GlobalRole.STUDENT,
        token=ATTENDEES[0]["Authorization"].split()[1],
    )
    barrier = threading.Barrier(5)

    def attempt(_: int) -> str:
        with db.session() as session:
            barrier.wait()
            try:
                submit_service(
                    session,
                    FakeEventGateway(),
                    FakeAttendanceGateway(),
                    user,
                    ENDED,
                    ResponseCreate(rating=5),
                )
                return "ok"
            except ConflictError:
                return "duplicate"

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(attempt, range(5)))
    assert results.count("ok") == 1 and results.count("duplicate") == 4


# ------------------------------------------------------------------ reports


def test_report_average_count_distribution(client):
    create_survey(client, questions=QUESTIONS)
    submit(
        client, ATTENDEES[0], rating=5, comment="Loved it", answers={"q1": 5, "q2": "More demos"}
    )
    submit(client, ATTENDEES[1], rating=4, answers={"q1": 3})
    submit(client, ATTENDEES[2], rating=4, comment="Good", answers={"q1": 4})

    report = client.get(f"/api/v1/events/{ENDED}/survey/report", headers=LEADER).json()
    overall = report["overall"]
    assert overall["count"] == 3
    assert overall["average"] == 4.33
    assert overall["distribution"] == {"1": 0, "2": 0, "3": 0, "4": 2, "5": 1}
    assert overall["distribution_percent"]["4"] == 66.7
    assert report["attendees"] == 4
    assert report["response_rate_percent"] == 75.0
    q1, q2 = report["questions"]
    assert q1["rating"]["average"] == 4.0
    assert q2["text_answers"] == ["More demos"]
    assert sorted(report["comments"]) == ["Good", "Loved it"]
    assert "user_id" not in str(report)  # comments are anonymous


def test_report_with_no_responses(client):
    create_survey(client)
    report = client.get(f"/api/v1/events/{ENDED}/survey/report", headers=LEADER).json()
    assert report["overall"]["count"] == 0 and report["overall"]["average"] is None


def test_report_is_for_organisers_only(client):
    create_survey(client)
    url = f"/api/v1/events/{ENDED}/survey/report"
    assert client.get(url, headers=ATTENDEES[0]).status_code == 403
    assert client.get(url, headers=OTHER_LEADER).status_code == 403
    assert client.get(url, headers=ADMIN).status_code == 200


def test_system_report_for_admin(client):
    create_survey(client, ENDED)
    create_survey(client, UPCOMING)
    submit(client, ATTENDEES[0], rating=5)
    submit(client, ATTENDEES[1], rating=3)
    assert client.get("/api/v1/reports/feedback", headers=LEADER).status_code == 403
    report = client.get("/api/v1/reports/feedback", headers=ADMIN).json()
    assert report["survey_count"] == 2
    assert report["response_count"] == 2
    assert report["average_rating"] == 4.0
    by_event = {e["event_id"]: e for e in report["events"]}
    assert by_event[ENDED]["average_rating"] == 4.0
    assert by_event[UPCOMING]["response_count"] == 0
