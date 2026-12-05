"""Survey rules: creation by organisers, one response per attendee after the event, reports.

A student may submit feedback only if all of these hold (checked in this order):
  survey exists · caller is a student · event not cancelled · not submitted yet ·
  survey open · event has ended · student attended (Attendance service).
The "once per student" rule is also a unique constraint in PostgreSQL, so
simultaneous double submissions can't both be saved.

Each comment's sentiment (positive / neutral / negative, see services/sentiment.py) is
stored with the response when it is submitted. Comments without one (submitted before
this feature existed, or while the model could not run) are analysed when a report is
built, or all at once by `python -m scripts.init_db`.
"""

import logging
from collections import Counter
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.feedback_service.models import Survey, SurveyResponse
from services.feedback_service.schemas.surveys import (
    ClubEventPoint,
    ClubFeedbackReport,
    ClubFeedbackSummary,
    ClubTrend,
    CommentOut,
    EligibilityOut,
    EventFeedbackSummary,
    MonthPoint,
    QuestionIn,
    QuestionReport,
    RatingStats,
    ResponseCreate,
    ResponseOut,
    SentimentStats,
    SurveyCreate,
    SurveyOut,
    SurveyReport,
    SurveyUpdate,
    SystemReport,
)
from services.feedback_service.services import sentiment
from services.feedback_service.services.gateways import (
    AttendanceGateway,
    ClubGateway,
    EventGateway,
)
from shared.auth import CurrentUser, GlobalRole
from shared.clients import EventInfo
from shared.database import utcnow
from shared.errors import (
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from shared.schemas import ClubAccessInfo

STARS = ("1", "2", "3", "4", "5")
MAX_TEXT_ANSWER = 2000
BACKFILL_BATCH = 200

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- helpers


def _organiser(
    event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, event_id: int
) -> tuple[EventInfo, ClubAccessInfo]:
    """Load the event and make sure the caller organises its club (or is an admin)."""
    event = event_gw.get_event(event_id, user.token)
    access = club_gw.get_access(event.club_id, user.token)
    if not access.can_manage_events:
        raise ForbiddenError("Only the club's organisers can manage this event's survey")
    return event, access


def _with_ids(questions: list[QuestionIn]) -> list[dict]:
    """Give extra questions stable ids q1, q2, ..."""
    return [{"id": f"q{i}", **q.model_dump()} for i, q in enumerate(questions, start=1)]


def _get_survey(db: Session, event_id: int) -> Survey:
    """The event's survey, or 404."""
    survey = db.scalar(select(Survey).where(Survey.event_id == event_id))
    if survey is None:
        raise NotFoundError("This event has no feedback survey", reason="no_survey")
    return survey


def _response_count(db: Session, survey_id: int) -> int:
    """Number of responses to a survey."""
    return (
        db.scalar(
            select(func.count())
            .select_from(SurveyResponse)
            .where(SurveyResponse.survey_id == survey_id)
        )
        or 0
    )


def to_survey_out(db: Session, survey: Survey) -> SurveyOut:
    """Convert a survey to its response schema (with the response count)."""
    return SurveyOut(
        id=survey.id,
        event_id=survey.event_id,
        club_id=survey.club_id,
        title=survey.title,
        description=survey.description,
        questions=survey.questions,
        is_open=survey.is_open,
        event_title=survey.event_title,
        club_name=survey.club_name,
        created_at=survey.created_at,
        response_count=_response_count(db, survey.id),
    )


def to_response_out(response: SurveyResponse) -> ResponseOut:
    """Convert a response to its schema."""
    return ResponseOut(
        id=response.id,
        survey_id=response.survey_id,
        event_id=response.event_id,
        rating=response.rating,
        comment=response.comment,
        answers=response.answers,
        created_at=response.created_at,
    )


def rating_stats(values: list[int]) -> RatingStats:
    """Average, count and distribution (counts and percentages) of 1-5 ratings."""
    counts = Counter(str(v) for v in values)
    total = len(values)
    return RatingStats(
        count=total,
        average=round(sum(values) / total, 2) if total else None,
        distribution={star: counts.get(star, 0) for star in STARS},
        distribution_percent={
            star: round(100 * counts.get(star, 0) / total, 1) if total else 0.0 for star in STARS
        },
    )


# ---------------------------------------------------------------- sentiment


def sentiment_stats(labels: Sequence[str | None]) -> SentimentStats:
    """Counts and percentages of positive / neutral / negative (None = no comment)."""
    counts = Counter(label for label in labels if label is not None)
    total = sum(counts.values())
    return SentimentStats(
        analysed=total,
        counts={label: counts.get(label, 0) for label in sentiment.LABELS},
        percent={
            label: round(100 * counts.get(label, 0) / total, 1) if total else 0.0
            for label in sentiment.LABELS
        },
    )


def _analyse_safely(comments: list[str | None]) -> list[tuple[str | None, float | None]]:
    """Run the model, but never let it break a submission or a report: on any error the
    comments stay unanalysed (and are retried by the next report)."""
    try:
        return sentiment.analyse_many(comments)
    except Exception:  # noqa: BLE001 - the model is optional for the rest of the flow
        logger.exception("Sentiment analysis failed; the comments stay unanalysed for now")
        return [(None, None)] * len(comments)


def _needs_sentiment(response: SurveyResponse) -> bool:
    return bool(response.comment and response.comment.strip()) and response.sentiment_label is None


def analyse_missing(db: Session, responses: Sequence[SurveyResponse]) -> int:
    """Give a sentiment to the non-empty comments among `responses` that have none yet.

    Returns how many were analysed (and saved).
    """
    pending = [r for r in responses if _needs_sentiment(r)]
    if not pending:
        return 0
    analysed = 0
    for response, (label, confidence) in zip(
        pending, _analyse_safely([r.comment for r in pending])
    ):
        if label is not None:
            response.sentiment_label, response.sentiment_confidence = label, confidence
            analysed += 1
    if analysed:
        db.commit()
    return analysed


def backfill_sentiment(db: Session) -> int:
    """Analyse every stored comment that has no sentiment yet (safe to re-run: comments
    that already have one are skipped). Returns how many were analysed."""
    total = 0
    last_id = 0
    while True:
        batch = db.scalars(
            select(SurveyResponse)
            .where(
                SurveyResponse.id > last_id,
                SurveyResponse.comment.is_not(None),
                SurveyResponse.sentiment_label.is_(None),
            )
            .order_by(SurveyResponse.id)
            .limit(BACKFILL_BATCH)
        ).all()
        if not batch:
            return total
        last_id = batch[-1].id
        total += analyse_missing(db, batch)


# ---------------------------------------------------------------- organisers


def create_survey(
    db: Session, event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, data: SurveyCreate
) -> Survey:
    """Organisers create the (single) feedback survey of an event."""
    event, access = _organiser(event_gw, club_gw, user, data.event_id)
    if event.status == "cancelled":
        raise ConflictError("This event has been cancelled", reason="event_cancelled")
    if db.scalar(select(Survey.id).where(Survey.event_id == event.id)) is not None:
        raise ConflictError("This event already has a feedback survey", reason="survey_exists")
    survey = Survey(
        event_id=event.id,
        club_id=event.club_id,
        title=data.title,
        description=data.description,
        questions=_with_ids(data.questions),
        is_open=True,
        created_by_user_id=user.id,
        event_title=event.title,
        club_name=access.club_name,
        event_end=event.end_time,
    )
    db.add(survey)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            "This event already has a feedback survey", reason="survey_exists"
        ) from exc
    db.refresh(survey)
    return survey


def update_survey(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    user: CurrentUser,
    event_id: int,
    data: SurveyUpdate,
) -> Survey:
    """Edit the questions (only before any response) or open/close the survey."""
    event, _ = _organiser(event_gw, club_gw, user, event_id)
    survey = _get_survey(db, event_id)
    changes_content = any(v is not None for v in (data.title, data.description, data.questions))
    if changes_content and _response_count(db, survey.id) > 0:
        raise ConflictError(
            "The survey already has responses, so its questions can't change "
            "(you can still close or reopen it)",
            reason="has_responses",
        )
    if data.title is not None:
        survey.title = data.title
    if data.description is not None:
        survey.description = data.description
    if data.questions is not None:
        survey.questions = _with_ids(data.questions)
    if data.is_open is not None:
        survey.is_open = data.is_open
    survey.event_title, survey.event_end = event.title, event.end_time  # keep the copy fresh
    db.commit()
    db.refresh(survey)
    return survey


def report(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    attendance_gw: AttendanceGateway,
    user: CurrentUser,
    event_id: int,
) -> SurveyReport:
    """Average rating, response count and distribution, per question too, and the
    sentiment of the comments.

    Comments and text answers are anonymous: no names are attached.
    """
    _organiser(event_gw, club_gw, user, event_id)
    survey = _get_survey(db, event_id)
    responses = db.scalars(
        select(SurveyResponse)
        .where(SurveyResponse.survey_id == survey.id)
        .order_by(SurveyResponse.created_at.desc())
    ).all()
    analyse_missing(db, responses)
    commented = [r for r in responses if r.comment]

    questions = []
    for q in survey.questions:
        answers = [r.answers.get(q["id"]) for r in responses if q["id"] in r.answers]
        if q["type"] == "rating":
            stats = rating_stats([int(a) for a in answers])
            questions.append(
                QuestionReport(id=q["id"], text=q["text"], type="rating", rating=stats)
            )
        else:
            texts = [str(a) for a in answers if str(a).strip()]
            questions.append(
                QuestionReport(id=q["id"], text=q["text"], type="text", text_answers=texts)
            )

    try:
        attendees: int | None = attendance_gw.attendee_count(event_id, user.token)
    except AppError:  # the report still works if the Attendance service is unavailable
        attendees = None
    rate = round(100 * len(responses) / attendees, 1) if attendees else None
    return SurveyReport(
        survey_id=survey.id,
        event_id=event_id,
        event_title=survey.event_title,
        club_name=survey.club_name,
        is_open=survey.is_open,
        attendees=attendees,
        response_rate_percent=rate,
        overall=rating_stats([r.rating for r in responses]),
        questions=questions,
        comments=[r.comment for r in commented],
        sentiment=sentiment_stats([r.sentiment_label for r in commented]),
        comment_sentiments=[
            CommentOut(
                text=r.comment,
                sentiment_label=r.sentiment_label,
                sentiment_confidence=r.sentiment_confidence,
            )
            for r in commented
        ],
    )


def system_report(db: Session) -> SystemReport:
    """Admin: feedback across every event that has a survey, with comment sentiment."""
    backfill_sentiment(db)
    rows = db.execute(
        select(Survey, func.count(SurveyResponse.id), func.avg(SurveyResponse.rating))
        .outerjoin(SurveyResponse, SurveyResponse.survey_id == Survey.id)
        .group_by(Survey.id)
        .order_by(Survey.event_end.desc())
    ).all()
    ratings = db.scalars(select(SurveyResponse.rating)).all()
    stats = rating_stats(list(ratings))
    labels_by_survey: dict[int, list[str]] = {}
    for survey_id, label, count in db.execute(
        select(SurveyResponse.survey_id, SurveyResponse.sentiment_label, func.count())
        .where(SurveyResponse.sentiment_label.is_not(None))
        .group_by(SurveyResponse.survey_id, SurveyResponse.sentiment_label)
    ).all():
        labels_by_survey.setdefault(survey_id, []).extend([label] * count)
    return SystemReport(
        survey_count=len(rows),
        response_count=stats.count,
        average_rating=stats.average,
        distribution=stats.distribution,
        sentiment=sentiment_stats([x for labels in labels_by_survey.values() for x in labels]),
        events=[
            EventFeedbackSummary(
                event_id=survey.event_id,
                event_title=survey.event_title,
                club_id=survey.club_id,
                club_name=survey.club_name,
                event_end=survey.event_end,
                response_count=count,
                average_rating=round(float(avg), 2) if avg is not None else None,
                sentiment=sentiment_stats(labels_by_survey.get(survey.id, [])),
            )
            for survey, count, avg in rows
        ],
    )


# ---------------------------------------------------------------- students


def get_survey(db: Session, event_gw: EventGateway, user: CurrentUser, event_id: int) -> Survey:
    """The survey of an event the user can see (drafts stay hidden from students)."""
    event_gw.get_event(event_id, user.token)
    return _get_survey(db, event_id)


def _blocking_reason(
    db: Session,
    attendance_gw: AttendanceGateway,
    user: CurrentUser,
    event: EventInfo,
    survey: Survey,
) -> tuple[str | None, SurveyResponse | None]:
    """Why the user can't submit (None if they can), plus their response if any."""
    mine = db.scalar(
        select(SurveyResponse).where(
            SurveyResponse.survey_id == survey.id, SurveyResponse.user_id == user.id
        )
    )
    if user.role != GlobalRole.STUDENT:
        return "not_a_student", None
    if event.status == "cancelled":
        return "event_cancelled", mine
    if mine is not None:
        return "already_submitted", mine
    if not survey.is_open:
        return "survey_closed", None
    if event.end_time > utcnow():
        return "event_not_ended", None
    if not attendance_gw.attended(event.id, user.id):
        return "not_attended", None
    return None, None


def eligibility(
    db: Session,
    event_gw: EventGateway,
    attendance_gw: AttendanceGateway,
    user: CurrentUser,
    event_id: int,
) -> EligibilityOut:
    """Tell the frontend whether to show the feedback form (and why not)."""
    event = event_gw.get_event(event_id, user.token)
    survey = db.scalar(select(Survey).where(Survey.event_id == event_id))
    if survey is None:
        return EligibilityOut(
            event_id=event_id,
            survey_exists=False,
            can_submit=False,
            reason="no_survey",
            response=None,
        )
    reason, mine = _blocking_reason(db, attendance_gw, user, event, survey)
    return EligibilityOut(
        event_id=event_id,
        survey_exists=True,
        can_submit=reason is None,
        reason=reason,
        response=to_response_out(mine) if mine else None,
    )


_ERRORS: dict[str, tuple[type[AppError], str]] = {
    "not_a_student": (ForbiddenError, "Only students can give feedback"),
    "event_cancelled": (ConflictError, "This event was cancelled"),
    "already_submitted": (ConflictError, "You have already given feedback for this event"),
    "survey_closed": (ConflictError, "This survey is closed"),
    "event_not_ended": (BadRequestError, "Feedback opens after the event has ended"),
    "not_attended": (ForbiddenError, "Only students who attended the event can give feedback"),
}


def _validate_answers(survey: Survey, answers: dict[str, int | str]) -> dict[str, int | str]:
    """Check answers against the survey's extra questions (400 on any problem)."""
    questions = {q["id"]: q for q in survey.questions}
    unknown = set(answers) - set(questions)
    if unknown:
        raise BadRequestError(f"Unknown question id(s): {', '.join(sorted(unknown))}")
    clean: dict[str, int | str] = {}
    for qid, q in questions.items():
        value = answers.get(qid)
        if isinstance(value, str):
            value = value.strip() or None
        if value is None:
            if q["required"]:
                raise BadRequestError(f"Please answer: {q['text']}")
            continue
        if q["type"] == "rating":
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
                raise BadRequestError(f"'{q['text']}' needs a rating from 1 to 5")
        elif not isinstance(value, str) or len(value) > MAX_TEXT_ANSWER:
            raise BadRequestError(f"'{q['text']}' needs a text answer (max {MAX_TEXT_ANSWER})")
        clean[qid] = value
    return clean


def submit(
    db: Session,
    event_gw: EventGateway,
    attendance_gw: AttendanceGateway,
    user: CurrentUser,
    event_id: int,
    data: ResponseCreate,
) -> SurveyResponse:
    """A student who attended submits feedback once, after the event."""
    event = event_gw.get_event(event_id, user.token)
    survey = _get_survey(db, event_id)
    reason, _ = _blocking_reason(db, attendance_gw, user, event, survey)
    if reason is not None:
        error_cls, message = _ERRORS[reason]
        raise error_cls(message, reason=reason)

    answers = _validate_answers(survey, data.answers)
    label, confidence = _analyse_safely([data.comment])[0]
    response = SurveyResponse(
        survey_id=survey.id,
        event_id=event_id,
        user_id=user.id,
        rating=data.rating,
        comment=data.comment,
        answers=answers,
        sentiment_label=label,
        sentiment_confidence=confidence,
    )
    db.add(response)
    try:
        db.commit()
    except IntegrityError as exc:  # a simultaneous duplicate submission won the race
        db.rollback()
        raise ConflictError(_ERRORS["already_submitted"][1], reason="already_submitted") from exc
    db.refresh(response)
    return response


# ---------------------------------------------------------------- club-level reports

TREND_WINDOW = 3  # events compared on each side
TREND_THRESHOLD = 0.5  # a change of half a star or more counts as a trend


def club_trend(points: list[ClubEventPoint]) -> ClubTrend:
    """Compare the latest events' average rating with the events before them.

    `points` must be oldest first; events without responses are ignored.
    """
    rated = [p for p in points if p.average_rating is not None]
    if len(rated) < 2:
        return ClubTrend(
            direction="insufficient_data",
            recent_average=None,
            previous_average=None,
            change=None,
            events_compared=len(rated),
        )
    window = min(TREND_WINDOW, len(rated) // 2)
    recent = rated[-window:]
    previous = rated[-2 * window : -window]

    def weighted(group: list[ClubEventPoint]) -> float:
        responses = sum(p.response_count for p in group)
        return sum(p.average_rating * p.response_count for p in group) / responses

    recent_avg, previous_avg = weighted(recent), weighted(previous)
    change = round(recent_avg - previous_avg, 2)
    if change <= -TREND_THRESHOLD:
        direction = "declining"
    elif change >= TREND_THRESHOLD:
        direction = "improving"
    else:
        direction = "stable"
    return ClubTrend(
        direction=direction,
        recent_average=round(recent_avg, 2),
        previous_average=round(previous_avg, 2),
        change=change,
        events_compared=len(recent) + len(previous),
    )


def _event_points(db: Session, club_id: int | None = None) -> list[tuple[Survey, ClubEventPoint]]:
    """Every survey (optionally of one club) with its response count and average, oldest first."""
    query = (
        select(Survey, func.count(SurveyResponse.id), func.avg(SurveyResponse.rating))
        .outerjoin(SurveyResponse, SurveyResponse.survey_id == Survey.id)
        .group_by(Survey.id)
        .order_by(Survey.event_end, Survey.id)
    )
    if club_id is not None:
        query = query.where(Survey.club_id == club_id)
    return [
        (
            survey,
            ClubEventPoint(
                event_id=survey.event_id,
                event_title=survey.event_title,
                event_end=survey.event_end,
                response_count=count,
                average_rating=round(float(avg), 2) if avg is not None else None,
            ),
        )
        for survey, count, avg in db.execute(query).all()
    ]


def club_report(
    db: Session, club_gw: ClubGateway, user: CurrentUser, club_id: int
) -> ClubFeedbackReport:
    """Feedback of one club over time: overall stats, event timeline, months, trend.

    For the club's President / Committee Leaders and admins.
    """
    access = club_gw.get_access(club_id, user.token)
    if not access.can_manage_events:
        raise ForbiddenError("Only the club's organisers can view its feedback report")
    rows = _event_points(db, club_id)
    points = [point for _, point in rows]
    ratings = db.execute(
        select(SurveyResponse.rating, Survey.event_end)
        .join(Survey, Survey.id == SurveyResponse.survey_id)
        .where(Survey.club_id == club_id)
    ).all()

    by_month: dict[str, list[int]] = {}
    for rating, event_end in ratings:
        by_month.setdefault(event_end.strftime("%Y-%m"), []).append(rating)
    months = [
        MonthPoint(
            month=month,
            response_count=len(values),
            average_rating=round(sum(values) / len(values), 2),
        )
        for month, values in sorted(by_month.items())
    ]
    return ClubFeedbackReport(
        club_id=club_id,
        club_name=access.club_name,
        survey_count=len(rows),
        overall=rating_stats([rating for rating, _ in ratings]),
        trend=club_trend(points),
        events=points,
        months=months,
    )


def clubs_overview(db: Session) -> list[ClubFeedbackSummary]:
    """Admin: every club with feedback, its average and its trend (declining first)."""
    per_club: dict[int, list[tuple[Survey, ClubEventPoint]]] = {}
    for survey, point in _event_points(db):
        per_club.setdefault(survey.club_id, []).append((survey, point))
    summaries = []
    for club_id, rows in per_club.items():
        points = [point for _, point in rows]
        responses = sum(p.response_count for p in points)
        total = sum((p.average_rating or 0) * p.response_count for p in points)
        summaries.append(
            ClubFeedbackSummary(
                club_id=club_id,
                club_name=rows[-1][0].club_name,
                survey_count=len(rows),
                response_count=responses,
                average_rating=round(total / responses, 2) if responses else None,
                last_event_end=points[-1].event_end,
                trend=club_trend(points),
            )
        )
    order = {"declining": 0, "stable": 1, "improving": 2, "insufficient_data": 3}
    return sorted(summaries, key=lambda s: (order[s.trend.direction], s.club_name.lower()))
