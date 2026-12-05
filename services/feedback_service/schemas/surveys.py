"""Survey, response, eligibility and report schemas."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
QuestionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)
]
MAX_EXTRA_QUESTIONS = 10


class QuestionIn(BaseModel):
    """An extra survey question: a 1-5 rating or a free-text answer."""

    text: QuestionText
    type: Literal["rating", "text"] = "rating"
    required: bool = False


class Question(QuestionIn):
    """A stored question with its id (``q1``, ``q2``...)."""

    id: str


class SurveyCreate(BaseModel):
    """Organisers create the feedback survey of an event."""

    event_id: int
    title: Title = "How was the event?"
    description: LongText = ""
    questions: list[QuestionIn] = Field(default_factory=list, max_length=MAX_EXTRA_QUESTIONS)


class SurveyUpdate(BaseModel):
    """Edit the survey text/questions (only before the first response) or open/close it."""

    title: Title | None = None
    description: LongText | None = None
    questions: list[QuestionIn] | None = Field(default=None, max_length=MAX_EXTRA_QUESTIONS)
    is_open: bool | None = None


class SurveyOut(BaseModel):
    """A survey as shown to students and organisers."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    club_id: int
    title: str
    description: str
    questions: list[Question]
    is_open: bool
    event_title: str
    club_name: str
    created_at: datetime
    response_count: int


class ResponseCreate(BaseModel):
    """A student's feedback: overall rating, optional comment, answers to extra questions."""

    rating: int = Field(ge=1, le=5)
    comment: LongText | None = None
    answers: dict[str, int | str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _blank_comment_is_none(self) -> Self:
        if self.comment == "":
            self.comment = None
        return self


class ResponseOut(BaseModel):
    """A submitted response (returned to its author)."""

    id: int
    survey_id: int
    event_id: int
    rating: int
    comment: str | None
    answers: dict[str, int | str]
    created_at: datetime


class EligibilityOut(BaseModel):
    """Can the current user give feedback for this event, and have they already?"""

    event_id: int
    survey_exists: bool
    can_submit: bool
    reason: str | None = Field(
        description="no_survey, survey_closed, event_not_ended, not_attended, already_submitted, "
        "not_a_student, event_cancelled"
    )
    response: ResponseOut | None


class RatingStats(BaseModel):
    """Average, count and 1-5 distribution of a rating question."""

    count: int
    average: float | None
    distribution: dict[str, int] = Field(description='Counts per star, keys "1".."5"')
    distribution_percent: dict[str, float]


SentimentLabel = Literal["positive", "neutral", "negative"]


class SentimentStats(BaseModel):
    """Sentiment of the comments (blank comments are not counted)."""

    analysed: int = Field(description="Non-empty comments that have a sentiment")
    counts: dict[str, int] = Field(description='Keys "positive", "neutral", "negative"')
    percent: dict[str, float] = Field(description="Share of `analysed`, 0-100")


class CommentOut(BaseModel):
    """An anonymous comment with its sentiment."""

    text: str
    sentiment_label: SentimentLabel | None
    sentiment_confidence: float | None = Field(description="Model probability, 0.0-1.0")


class QuestionReport(BaseModel):
    """Results for one extra question."""

    id: str
    text: str
    type: str
    rating: RatingStats | None = None
    text_answers: list[str] | None = None


class SurveyReport(BaseModel):
    """Organiser/admin report for one event's survey (comments are anonymous)."""

    survey_id: int
    event_id: int
    event_title: str
    club_name: str
    is_open: bool
    attendees: int | None = Field(description="Students checked in (for the response rate)")
    response_rate_percent: float | None
    overall: RatingStats
    questions: list[QuestionReport]
    comments: list[str]
    sentiment: SentimentStats
    comment_sentiments: list[CommentOut] = Field(
        description="The same comments as `comments` (same order), with their sentiment"
    )


class EventFeedbackSummary(BaseModel):
    """One row of the system-wide feedback report."""

    event_id: int
    event_title: str
    club_id: int
    club_name: str
    event_end: datetime
    response_count: int
    average_rating: float | None
    sentiment: SentimentStats


class SystemReport(BaseModel):
    """System-wide feedback report for administrators."""

    survey_count: int
    response_count: int
    average_rating: float | None
    distribution: dict[str, int]
    sentiment: SentimentStats
    events: list[EventFeedbackSummary]


class AttendanceCheck(BaseModel):
    """Result of the Attendance service's internal attendance check."""

    model_config = ConfigDict(extra="ignore")

    attended: bool


class ClubTrend(BaseModel):
    """Is the club's feedback getting better or worse?

    Compares the average rating of its most recent events (up to 3 with feedback)
    with the events before them.
    """

    direction: Literal["improving", "stable", "declining", "insufficient_data"]
    recent_average: float | None
    previous_average: float | None
    change: float | None
    events_compared: int


class ClubEventPoint(BaseModel):
    """One event on a club's feedback timeline."""

    event_id: int
    event_title: str
    event_end: datetime
    response_count: int
    average_rating: float | None


class MonthPoint(BaseModel):
    """Feedback for a club's events that ended in one month."""

    month: str = Field(description="YYYY-MM")
    response_count: int
    average_rating: float | None


class ClubFeedbackReport(BaseModel):
    """Feedback for one club over time (organisers of that club, or admins)."""

    club_id: int
    club_name: str
    survey_count: int
    overall: RatingStats
    trend: ClubTrend
    events: list[ClubEventPoint] = Field(description="Oldest first, so it reads as a timeline")
    months: list[MonthPoint]


class ClubFeedbackSummary(BaseModel):
    """One club in the admin's all-clubs overview."""

    club_id: int
    club_name: str
    survey_count: int
    response_count: int
    average_rating: float | None
    last_event_end: datetime | None
    trend: ClubTrend
