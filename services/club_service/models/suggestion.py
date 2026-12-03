"""Suggestions from students to the administrators."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.club_service.database import Base, table_ref
from services.club_service.models.enums import (
    SuggestionCategory,
    SuggestionStatus,
    enum_column_type,
)
from services.club_service.models.user import User
from shared.database import TimestampMixin


class Suggestion(TimestampMixin, Base):
    """A student's idea for the administrators: an event or workshop, a team around a
    shared interest, a new club, or an improvement to the site."""

    __tablename__ = "suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey(table_ref("users.id"), ondelete="CASCADE"))
    category: Mapped[SuggestionCategory] = mapped_column(
        enum_column_type(SuggestionCategory, "suggestion_category")
    )
    title: Mapped[str] = mapped_column(String(150))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[SuggestionStatus] = mapped_column(
        enum_column_type(SuggestionStatus, "suggestion_status"), default=SuggestionStatus.NEW
    )
    admin_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    reviewed_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    author: Mapped[User] = relationship(lazy="joined")

    __table_args__ = (Index("ix_suggestions_status_created", "status", "created_at"),)
