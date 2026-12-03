"""Event model."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from services.event_service.database import Base
from shared.database import TimestampMixin
from shared.enums import enum_column_type


class EventStatus(StrEnum):
    """Event lifecycle: drafts are visible only to organisers; students see published events."""

    DRAFT = "draft"
    PUBLISHED = "published"
    CANCELLED = "cancelled"


class EventMode(StrEnum):
    """Where an event or workshop happens."""

    IN_PERSON = "in_person"
    ONLINE = "online"


class Event(TimestampMixin, Base):
    """A club event. `club_id` and `created_by_user_id` are logical references to the
    Club & Membership service (validated through its REST API, not foreign keys)."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(String(200))
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Seat limit; empty means unlimited (online events usually have no room limit).
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mode: Mapped[EventMode] = mapped_column(
        enum_column_type(EventMode, "event_mode"),
        default=EventMode.IN_PERSON,
        server_default=EventMode.IN_PERSON.value,
    )
    # Online events: the meeting link (only organisers and registered students get it).
    meeting_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Set on volunteering events: the hours each checked-in student is credited with.
    volunteer_hours: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    status: Mapped[EventStatus] = mapped_column(
        enum_column_type(EventStatus, "event_status"), default=EventStatus.DRAFT
    )
    created_by_user_id: Mapped[int] = mapped_column(Integer)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancellation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("end_time > start_time", name="time_order"),
        CheckConstraint("capacity > 0", name="capacity_positive"),
        CheckConstraint(
            "volunteer_hours IS NULL OR (volunteer_hours > 0 AND volunteer_hours <= 24)",
            name="volunteer_hours_range",
        ),
        Index("ix_events_status_start", "status", "start_time"),
    )
