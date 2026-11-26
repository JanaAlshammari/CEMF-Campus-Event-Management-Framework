"""Registration and Ticket models."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.registration_service.database import Base, table_ref
from shared.database import TimestampMixin
from shared.enums import enum_column_type


class RegistrationStatus(StrEnum):
    """A confirmed registration holds a seat; a cancelled one doesn't."""

    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


class CancelReason(StrEnum):
    """Why a registration was cancelled."""

    STUDENT = "student"
    EVENT_CANCELLED = "event_cancelled"


class Registration(TimestampMixin, Base):
    """A student's seat at an event.

    `event_id`, `club_id` and `user_id` are logical references to the Event and
    Club & Membership services (validated through their REST APIs).
    """

    __tablename__ = "registrations"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    status: Mapped[RegistrationStatus] = mapped_column(
        enum_column_type(RegistrationStatus, "registration_status"),
        default=RegistrationStatus.CONFIRMED,
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_reason: Mapped[CancelReason | None] = mapped_column(
        enum_column_type(CancelReason, "cancel_reason"), nullable=True
    )

    ticket: Mapped["Ticket"] = relationship(
        back_populates="registration", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        # At most ONE confirmed registration per student per event (holds under concurrency).
        # Cancelled registrations don't count, so a student may register again later.
        Index(
            "uq_registrations_one_active_per_student",
            "event_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'confirmed'"),
        ),
    )


class Ticket(TimestampMixin, Base):
    """The digital ticket of a registration; its QR code encodes only `ticket_code`.

    `checked_in_at` is set (once) when the Attendance service checks the ticket in.
    """

    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    registration_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("registrations.id"), ondelete="CASCADE"), unique=True
    )
    ticket_code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    registration: Mapped[Registration] = relationship(back_populates="ticket")
