"""Feedback endpoints: surveys (organisers), responses (students), reports."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from services.feedback_service.database import get_db
from services.feedback_service.schemas.surveys import (
    ClubFeedbackReport,
    ClubFeedbackSummary,
    EligibilityOut,
    ResponseCreate,
    ResponseOut,
    SurveyCreate,
    SurveyOut,
    SurveyReport,
    SurveyUpdate,
    SystemReport,
)
from services.feedback_service.services import surveys as survey_service
from services.feedback_service.services.gateways import (
    AttendanceGateway,
    ClubGateway,
    EventGateway,
    get_attendance_gateway,
    get_club_gateway,
    get_event_gateway,
)
from shared.auth import CurrentUser, get_current_user, require_admin

router = APIRouter(tags=["feedback"])


@router.post("/surveys", response_model=SurveyOut, status_code=status.HTTP_201_CREATED)
def create_survey(
    data: SurveyCreate,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> SurveyOut:
    """**Organisers:** create the event's feedback survey (one per event).

    Every survey asks for an overall 1-5 rating and an optional comment; add up to 10
    extra `rating` or `text` questions.
    """
    survey = survey_service.create_survey(db, event_gw, club_gw, user, data)
    return survey_service.to_survey_out(db, survey)


@router.get("/events/{event_id}/survey", response_model=SurveyOut)
def get_survey(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    db: Session = Depends(get_db),
) -> SurveyOut:
    """The event's survey (404 with `reason: no_survey` if there isn't one)."""
    return survey_service.to_survey_out(db, survey_service.get_survey(db, event_gw, user, event_id))


@router.patch("/events/{event_id}/survey", response_model=SurveyOut)
def update_survey(
    event_id: int,
    data: SurveyUpdate,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> SurveyOut:
    """**Organisers:** edit questions (before the first response) or open/close the survey."""
    survey = survey_service.update_survey(db, event_gw, club_gw, user, event_id, data)
    return survey_service.to_survey_out(db, survey)


@router.get("/events/{event_id}/survey/eligibility", response_model=EligibilityOut)
def eligibility(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    attendance_gw: AttendanceGateway = Depends(get_attendance_gateway),
    db: Session = Depends(get_db),
) -> EligibilityOut:
    """Can you give feedback for this event? If not, `reason` says why."""
    return survey_service.eligibility(db, event_gw, attendance_gw, user, event_id)


@router.post(
    "/events/{event_id}/survey/responses",
    response_model=ResponseOut,
    status_code=status.HTTP_201_CREATED,
)
def submit_response(
    event_id: int,
    data: ResponseCreate,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    attendance_gw: AttendanceGateway = Depends(get_attendance_gateway),
    db: Session = Depends(get_db),
) -> ResponseOut:
    """**Students who attended:** submit feedback once, after the event has ended.

    Rejections carry a `reason`: `not_a_student`, `event_cancelled`, `already_submitted`,
    `survey_closed`, `event_not_ended`, `not_attended`.
    """
    response = survey_service.submit(db, event_gw, attendance_gw, user, event_id, data)
    return survey_service.to_response_out(response)


@router.get("/events/{event_id}/survey/report", response_model=SurveyReport)
def survey_report(
    event_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    attendance_gw: AttendanceGateway = Depends(get_attendance_gateway),
    db: Session = Depends(get_db),
) -> SurveyReport:
    """**Organisers / Admin:** average rating, response count, distribution, per-question
    results and anonymous comments, with the comments' sentiment (positive / neutral /
    negative counts and percentages over the non-empty comments)."""
    return survey_service.report(db, event_gw, club_gw, attendance_gw, user, event_id)


@router.get("/reports/feedback", response_model=SystemReport)
def system_report(
    _: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)
) -> SystemReport:
    """**Admin:** feedback across all events, with comment sentiment overall and per event."""
    return survey_service.system_report(db)


@router.get("/clubs/{club_id}/feedback/report", response_model=ClubFeedbackReport)
def club_feedback_report(
    club_id: int,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> ClubFeedbackReport:
    """**Club organisers / Admin:** one club's feedback over time: overall average and
    distribution, every event in date order, monthly averages, and a trend that flags
    a drop of half a star or more (`declining`)."""
    return survey_service.club_report(db, club_gw, user, club_id)


@router.get("/reports/feedback/clubs", response_model=list[ClubFeedbackSummary])
def clubs_feedback_overview(
    _: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)
) -> list[ClubFeedbackSummary]:
    """**Admin:** every club's average rating, response count and trend
    (declining clubs first)."""
    return survey_service.clubs_overview(db)
