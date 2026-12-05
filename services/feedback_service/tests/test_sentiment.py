"""Tests for the Arabic/English sentiment analysis of feedback comments."""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from services.feedback_service.database import db
from services.feedback_service.models import Survey, SurveyResponse
from services.feedback_service.services import sentiment
from services.feedback_service.services.surveys import backfill_sentiment
from services.feedback_service.tests.conftest import (
    ADMIN,
    ATTENDEE_IDS,
    ATTENDEES,
    ENDED,
    LEADER,
    OTHER_LEADER,
    UPCOMING,
    create_survey,
    submit,
)

REPORT = f"/api/v1/events/{ENDED}/survey/report"


# ------------------------------------------------------------------ the model


@pytest.mark.parametrize("blank", [None, "", "   ", "\n\t "])
def test_blank_comments_have_no_sentiment(blank):
    assert sentiment.analyse(blank) == (None, None)


@pytest.mark.parametrize(
    ("comment", "expected"),
    [
        ("I loved this workshop, the speaker was excellent", "positive"),
        ("Really great event, thank you so much", "positive"),
        ("Terrible event, boring and badly organised", "negative"),
        ("What a waste of time, I regret coming", "negative"),
        ("The workshop is on Monday in building 500", "neutral"),
    ],
)
def test_english_comments(comment, expected):
    label, confidence = sentiment.analyse(comment)
    assert label == expected
    assert 0.0 < confidence <= 1.0


@pytest.mark.parametrize(
    ("comment", "expected"),
    [
        ("الورشة رائعة والمدربة ممتازة", "positive"),
        ("شكرا لكم استفدت كثير من الفعالية", "positive"),
        ("الفعالية مملة والتنظيم سيء", "negative"),
        ("مضيعة وقت وما استفدت شيء", "negative"),
        ("الورشة يوم الاثنين في مبنى 500", "neutral"),
    ],
)
def test_arabic_comments(comment, expected):
    label, confidence = sentiment.analyse(comment)
    assert label == expected
    assert 0.0 < confidence <= 1.0


def test_analyse_many_keeps_the_order_and_skips_blanks():
    results = sentiment.analyse_many(["Excellent session", None, "  ", "الفعالية مملة"])
    assert results[1] == results[2] == (None, None)
    assert results[0][0] == "positive" and results[3][0] == "negative"
    assert type(results[0][0]) is str and type(results[0][1]) is float  # JSON/DB friendly


def test_arabic_spelling_variants_are_normalised():
    assert sentiment.normalise("رَائِعـــة") == sentiment.normalise("رائعة")
    assert sentiment.normalise("إ") == sentiment.normalise("أ") == sentiment.normalise("آ") == "ا"
    assert sentiment.normalise("مدرسة مستشفى") == "مدرسه مستشفي"
    assert sentiment.normalise("ممتااااز") == "ممتااز"
    assert sentiment.normalise("SOOOO Good") == "soo good"


def test_training_data_is_balanced():
    _, labels, languages = sentiment.load_dataset(sentiment.TRAINING_DATA)
    for language in ("ar", "en"):
        for label in sentiment.LABELS:
            pairs = list(zip(labels, languages))
            assert pairs.count((label, language)) == 100


# ------------------------------------------------------------------ storage


def _stored(user_id: int) -> SurveyResponse:
    with db.session() as session:
        return session.scalar(select(SurveyResponse).where(SurveyResponse.user_id == user_id))


def test_submitting_stores_the_sentiment(client):
    create_survey(client)
    assert submit(client, ATTENDEES[0], comment="الفعالية رائعة جدا").status_code == 201
    assert submit(client, ATTENDEES[1], rating=4).status_code == 201  # no comment
    commented, blank = _stored(ATTENDEE_IDS[0]), _stored(ATTENDEE_IDS[1])
    assert commented.sentiment_label == "positive"
    assert 0.0 < commented.sentiment_confidence <= 1.0
    assert blank.sentiment_label is None and blank.sentiment_confidence is None


def test_a_model_failure_never_blocks_a_submission(client, monkeypatch):
    create_survey(client)

    def broken(_comments):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(sentiment, "analyse_many", broken)
    assert submit(client, ATTENDEES[0], comment="Boring and too long").status_code == 201
    assert _stored(ATTENDEE_IDS[0]).sentiment_label is None
    assert client.get(REPORT, headers=LEADER).json()["sentiment"]["analysed"] == 0

    monkeypatch.undo()  # the model works again: the next report fills the gap
    assert client.get(REPORT, headers=LEADER).json()["sentiment"]["counts"]["negative"] == 1
    assert _stored(ATTENDEE_IDS[0]).sentiment_label == "negative"


def _old_response(user_id: int, comment: str | None) -> None:
    """A response saved before sentiment analysis existed (no label)."""
    with db.session() as session:
        survey = session.scalar(select(Survey).where(Survey.event_id == ENDED))
        session.add(
            SurveyResponse(
                survey_id=survey.id, event_id=ENDED, user_id=user_id, rating=3, comment=comment
            )
        )
        session.commit()


def test_backfill_analyses_old_comments_once(client):
    create_survey(client)
    _old_response(ATTENDEE_IDS[0], "Excellent speaker and great organisation")
    _old_response(ATTENDEE_IDS[1], None)
    with db.session() as session:
        assert backfill_sentiment(session) == 1
        assert backfill_sentiment(session) == 0  # safe to re-run
    assert _stored(ATTENDEE_IDS[0]).sentiment_label == "positive"
    assert _stored(ATTENDEE_IDS[1]).sentiment_label is None


def test_the_report_analyses_old_comments_too(client):
    create_survey(client)
    _old_response(ATTENDEE_IDS[0], "ما استفدت شيء والتنظيم سيء")
    report = client.get(REPORT, headers=LEADER).json()
    assert report["sentiment"]["counts"]["negative"] == 1
    assert _stored(ATTENDEE_IDS[0]).sentiment_label == "negative"


def test_the_database_only_accepts_the_three_labels(client):
    create_survey(client)
    _old_response(ATTENDEE_IDS[0], "ok")
    with db.session() as session:
        row = session.scalar(select(SurveyResponse))
        row.sentiment_label = "angry"
        with pytest.raises(IntegrityError):
            session.commit()


# ------------------------------------------------------------------ reports


def test_report_counts_and_percentages_ignore_blank_comments(client):
    create_survey(client)
    submit(client, ATTENDEES[0], rating=5, comment="الورشة ممتازة والمدربة رائعة")
    submit(client, ATTENDEES[1], rating=5, comment="Loved it, great speakers")
    submit(client, ATTENDEES[2], rating=1, comment="Terrible organisation, very boring")
    submit(client, ATTENDEES[3], rating=4)  # no comment: not counted

    report = client.get(REPORT, headers=LEADER).json()
    assert report["sentiment"] == {
        "analysed": 3,
        "counts": {"positive": 2, "neutral": 0, "negative": 1},
        "percent": {"positive": 66.7, "neutral": 0.0, "negative": 33.3},
    }
    details = report["comment_sentiments"]
    assert [d["text"] for d in details] == report["comments"]  # same comments, same order
    assert all(0.0 < d["sentiment_confidence"] <= 1.0 for d in details)
    assert report["overall"]["count"] == 4  # the rating statistics are unchanged
    assert "user_id" not in str(report)  # still anonymous


def test_report_without_comments_has_empty_sentiment(client):
    create_survey(client)
    submit(client, ATTENDEES[0], rating=3)
    sentiment_stats = client.get(REPORT, headers=LEADER).json()["sentiment"]
    assert sentiment_stats["analysed"] == 0
    assert sentiment_stats["percent"] == {"positive": 0.0, "neutral": 0.0, "negative": 0.0}


def test_sentiment_report_keeps_the_organiser_checks(client):
    create_survey(client)
    submit(client, ATTENDEES[0], comment="Great event")
    assert client.get(REPORT).status_code == 401
    assert client.get(REPORT, headers={"Authorization": "Bearer not-a-token"}).status_code == 401
    assert client.get(REPORT, headers=ATTENDEES[0]).status_code == 403
    assert client.get(REPORT, headers=OTHER_LEADER).status_code == 403
    for organiser in (LEADER, ADMIN):
        response = client.get(REPORT, headers=organiser)
        assert response.status_code == 200
        assert response.json()["sentiment"]["counts"]["positive"] == 1


def test_system_report_has_sentiment_overall_and_per_event(client):
    create_survey(client, ENDED)
    create_survey(client, UPCOMING)
    submit(client, ATTENDEES[0], comment="Excellent and very useful")
    submit(client, ATTENDEES[1], comment="مضيعة وقت وما استفدت شيء")
    submit(client, ATTENDEES[2])
    assert client.get("/api/v1/reports/feedback", headers=LEADER).status_code == 403
    report = client.get("/api/v1/reports/feedback", headers=ADMIN).json()
    assert report["sentiment"]["analysed"] == 2
    assert report["sentiment"]["counts"] == {"positive": 1, "neutral": 0, "negative": 1}
    by_event = {e["event_id"]: e for e in report["events"]}
    assert by_event[ENDED]["sentiment"]["analysed"] == 2
    assert by_event[UPCOMING]["sentiment"]["analysed"] == 0
