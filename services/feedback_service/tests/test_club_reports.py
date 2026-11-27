"""Tests for per-club feedback reports, trends and the admin club overview."""

from datetime import datetime, timedelta, timezone

from services.feedback_service.database import db
from services.feedback_service.models import Survey, SurveyResponse
from services.feedback_service.schemas.surveys import ClubEventPoint
from services.feedback_service.services.surveys import club_trend
from services.feedback_service.tests.conftest import ADMIN, ATTENDEES, LEADER

START = datetime(2026, 1, 15, 15, tzinfo=timezone.utc)


def _seed_history(club_id: int, club_name: str, ratings_per_event: list[list[int]]) -> None:
    """One survey per event (a month apart, oldest first) with the given ratings."""
    with db.session() as session:
        for index, ratings in enumerate(ratings_per_event):
            event_end = START + timedelta(days=31 * index)
            survey = Survey(
                event_id=1000 * club_id + index,
                club_id=club_id,
                title="Feedback",
                description="",
                questions=[],
                is_open=True,
                created_by_user_id=1,
                event_title=f"{club_name} event {index + 1}",
                club_name=club_name,
                event_end=event_end,
            )
            session.add(survey)
            session.flush()
            for user_id, rating in enumerate(ratings, start=1):
                session.add(
                    SurveyResponse(
                        survey_id=survey.id,
                        event_id=survey.event_id,
                        user_id=user_id,
                        rating=rating,
                        answers={},
                    )
                )
        session.commit()


def _point(average: float | None, responses: int = 3) -> ClubEventPoint:
    return ClubEventPoint(
        event_id=1,
        event_title="e",
        event_end=START,
        response_count=responses if average is not None else 0,
        average_rating=average,
    )


def test_trend_directions():
    assert club_trend([_point(5), _point(5), _point(3), _point(3)]).direction == "declining"
    assert club_trend([_point(3), _point(3), _point(4.5), _point(5)]).direction == "improving"
    assert club_trend([_point(4), _point(4.2), _point(4.1), _point(3.9)]).direction == "stable"
    assert club_trend([_point(4)]).direction == "insufficient_data"
    assert club_trend([_point(4), _point(None), _point(None)]).direction == "insufficient_data"


def test_trend_compares_last_three_events_with_the_three_before():
    trend = club_trend([_point(r) for r in (2, 5, 5, 5, 3, 3, 3)])  # oldest one ignored
    assert trend.previous_average == 5.0 and trend.recent_average == 3.0
    assert trend.change == -2.0 and trend.events_compared == 6


def test_club_report_timeline_months_and_declining_trend(client):
    _seed_history(
        10,
        "Computer Science Club",
        [[5, 5, 5], [5, 4, 5], [5, 5, 4], [3, 3, 4], [3, 2, 3], [3, 3, 2]],
    )
    report = client.get("/api/v1/clubs/10/feedback/report", headers=LEADER)
    assert report.status_code == 200
    body = report.json()
    assert body["club_name"] == "Computer Science Club"
    assert body["survey_count"] == 6
    assert body["overall"]["count"] == 18
    assert [e["event_title"] for e in body["events"]][0] == "Computer Science Club event 1"
    assert [e["average_rating"] for e in body["events"]] == [5.0, 4.67, 4.67, 3.33, 2.67, 2.67]
    assert [m["month"] for m in body["months"]][:2] == ["2026-01", "2026-02"]
    trend = body["trend"]
    assert trend["direction"] == "declining"
    assert trend["previous_average"] == 4.78 and trend["recent_average"] == 2.89


def test_club_report_is_for_that_clubs_organisers_and_admins(client):
    _seed_history(10, "Computer Science Club", [[4]])
    assert client.get("/api/v1/clubs/10/feedback/report", headers=ATTENDEES[0]).status_code == 403
    assert client.get("/api/v1/clubs/10/feedback/report", headers=ADMIN).status_code == 200


def test_club_without_feedback_has_an_empty_report(client):
    body = client.get("/api/v1/clubs/77/feedback/report", headers=LEADER).json()
    assert body["survey_count"] == 0 and body["overall"]["average"] is None
    assert body["trend"]["direction"] == "insufficient_data"


def test_admin_overview_groups_by_club_with_declining_first(client):
    _seed_history(10, "Computer Science Club", [[5, 5], [5, 5], [2, 3], [2, 2]])
    _seed_history(11, "Photography Club", [[4, 4], [5, 4, 4]])  # 4.0 -> 4.33: stable
    assert client.get("/api/v1/reports/feedback/clubs", headers=LEADER).status_code == 403
    overview = client.get("/api/v1/reports/feedback/clubs", headers=ADMIN).json()
    assert [c["club_name"] for c in overview] == ["Computer Science Club", "Photography Club"]
    cs, photo = overview
    assert cs["trend"]["direction"] == "declining"
    assert cs["survey_count"] == 4 and cs["response_count"] == 8
    assert cs["average_rating"] == 3.62
    assert photo["trend"]["direction"] == "stable" and photo["average_rating"] == 4.2
