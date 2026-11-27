"""Check-in state, Attendance and Certificate models."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.attendance_service.database import Base, table_ref
from shared.database import TimestampMixin
from shared.enums import enum_column_type


class CheckInMethod(StrEnum):
    """How a ticket was checked in."""

    QR = "qr"
    MANUAL = "manual"


class CertificateStatus(StrEnum):
    """Certificates are created as `pending`; the PDF is rendered in the background."""

    PENDING = "pending"
    ISSUED = "issued"
    FAILED = "failed"


class EmailStatus(StrEnum):
    """Delivery of a certificate by email."""

    NOT_SENT = "not_sent"
    SENT = "sent"
    FAILED = "failed"


class EventCheckIn(TimestampMixin, Base):
    """Whether organisers have opened check-in for an event (one row per event)."""

    __tablename__ = "event_checkins"

    event_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    is_open: Mapped[bool] = mapped_column(Boolean, default=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opened_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Set when organisers finalise attendance after the event and issue certificates.
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finalized_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Attendance(TimestampMixin, Base):
    """A student's check-in at an event. One per ticket and one per student per event.

    `event_id`, `club_id`, `registration_id` and `user_id` are logical references
    to other services.
    """

    __tablename__ = "attendances"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    registration_id: Mapped[int] = mapped_column(Integer, unique=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    ticket_code: Mapped[str] = mapped_column(String(20), unique=True)
    method: Mapped[CheckInMethod] = mapped_column(enum_column_type(CheckInMethod, "checkin_method"))
    checked_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    checked_in_by_user_id: Mapped[int] = mapped_column(Integer)

    certificate: Mapped["Certificate | None"] = relationship(
        back_populates="attendance", uselist=False
    )

    __table_args__ = (UniqueConstraint("event_id", "user_id", name="uq_attendances_event_user"),)


class Certificate(TimestampMixin, Base):
    """A PDF certificate of attendance with a unique public id.

    The names and dates printed on it are copied here at check-in time, so the
    PDF can be rendered in the background without calling other services.
    """

    __tablename__ = "certificates"

    id: Mapped[int] = mapped_column(primary_key=True)
    certificate_uid: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    attendance_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("attendances.id"), ondelete="CASCADE"), unique=True
    )
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    status: Mapped[CertificateStatus] = mapped_column(
        enum_column_type(CertificateStatus, "certificate_status"),
        default=CertificateStatus.PENDING,
    )
    file_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Email delivery (post-event issuance)
    recipient_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_status: Mapped[EmailStatus] = mapped_column(
        enum_column_type(EmailStatus, "email_status"),
        default=EmailStatus.NOT_SENT,
        server_default=EmailStatus.NOT_SENT.value,
    )
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    email_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    student_name: Mapped[str] = mapped_column(String(150))
    event_title: Mapped[str] = mapped_column(String(200))
    club_name: Mapped[str] = mapped_column(String(150))
    event_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    event_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    attendance: Mapped[Attendance] = relationship(back_populates="certificate")
