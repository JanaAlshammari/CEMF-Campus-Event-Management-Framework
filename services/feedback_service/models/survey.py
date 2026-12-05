"""Survey and SurveyResponse models."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.feedback_service.database import Base, table_ref
from shared.database import TimestampMixin


class Survey(TimestampMixin, Base):
    """The post-event feedback survey of one event.

    Every survey asks for an overall rating (1-5) and an optional comment; organisers
    can add extra questions (stored in `questions` as JSON). `event_title` and
    `club_name` are copied at creation so system-wide reports need no extra calls.
    """

    __tablename__ = "surveys"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, unique=True)
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_user_id: Mapped[int] = mapped_column(Integer)
    event_title: Mapped[str] = mapped_column(String(200))
    club_name: Mapped[str] = mapped_column(String(150))
    event_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    responses: Mapped[list["SurveyResponse"]] = relationship(
        back_populates="survey", cascade="all, delete-orphan"
    )


class SurveyResponse(TimestampMixin, Base):
    """One student's answers to a survey (at most one per student per survey)."""

    __tablename__ = "survey_responses"

    id: Mapped[int] = mapped_column(primary_key=True)
    survey_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("surveys.id"), ondelete="CASCADE"), index=True
    )
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    rating: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # Sentiment of `comment` (services/sentiment.py); both NULL when there is no comment
    # or it has not been analysed yet. Added to existing tables by scripts.init_db.
    sentiment_label: Mapped[str | None] = mapped_column(String(10), nullable=True)
    sentiment_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    survey: Mapped[Survey] = relationship(back_populates="responses")

    __table_args__ = (
        UniqueConstraint("survey_id", "user_id", name="uq_survey_responses_once_per_student"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),
        CheckConstraint(
            "sentiment_label IS NULL OR sentiment_label IN ('positive', 'neutral', 'negative')",
            name="sentiment_label_values",
        ),
    )
