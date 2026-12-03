"""Check-in state, Attendance and Certificate models."""

from datetime import date, datetime
from enum import StrEnum

from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.attendance_service.database import Base, table_ref
from shared.database import TimestampMixin
from shared.enums import enum_column_type


class CheckInMethod(StrEnum):
    """How a ticket was checked in."""

    QR = "qr"
    MANUAL = "manual"
    KIOSK = "kiosk"  # the attendee checked themselves in at the entrance kiosk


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

    # Printed details of the organising club, copied from the Club service when the PDF
    # is first rendered: its college (the issuer) and its logo.
    club_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    college_name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    college_name_ar: Mapped[str] = mapped_column(String(200), default="", server_default="")
    club_logo_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Layout the stored PDF was rendered with; older PDFs are rendered again on download.
    template_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # Students only see a certificate once it is published (attendance: by the event's
    # organisers after the event; end of term: by a club president / vice president or an
    # admin). Certificates that existed before publishing was introduced count as published.
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="true")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    attendance: Mapped[Attendance] = relationship(back_populates="certificate")


class TermCertificate(TimestampMixin, Base):
    """An end-of-term volunteering certificate: a student's total volunteer hours in a
    term, for the clubs of one college (the college that issues it).

    Issued by an admin after the term has ended (Volunteer reports). Issuing the same
    term again updates the hours and renders the PDF again. Names, clubs and hours are
    copied here so the PDF can be rendered and verified later.
    """

    __tablename__ = "term_certificates"

    id: Mapped[int] = mapped_column(primary_key=True)
    certificate_uid: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    student_name: Mapped[str] = mapped_column(String(150))
    term_label: Mapped[str] = mapped_column(String(120))
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # 0 when the clubs have no college; part of the "one per student, term and college" key
    college_key: Mapped[int] = mapped_column(Integer, default=0)
    college_name: Mapped[str] = mapped_column(String(200), default="")
    college_name_ar: Mapped[str] = mapped_column(String(200), default="")
    # [{"id", "name", "hours", "logo_path"}], most hours first
    clubs: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    volunteer_hours: Mapped[float] = mapped_column(Float)
    event_count: Mapped[int] = mapped_column(Integer)
    status: Mapped[CertificateStatus] = mapped_column(
        enum_column_type(CertificateStatus, "term_certificate_status"),
        default=CertificateStatus.PENDING,
    )
    file_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    issued_by_user_id: Mapped[int] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    template_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # Students only see a certificate once it is published (attendance: by the event's
    # organisers after the event; end of term: by a club president / vice president or an
    # admin). Certificates that existed before publishing was introduced count as published.
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="true")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # email delivery when it is published
    recipient_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_status: Mapped[EmailStatus] = mapped_column(
        enum_column_type(EmailStatus, "term_email_status"),
        default=EmailStatus.NOT_SENT,
        server_default=EmailStatus.NOT_SENT.value,
    )
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    email_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "period_start",
            "period_end",
            "college_key",
            name="uq_term_certificates_student_term_college",
        ),
    )


class ActivityKind(StrEnum):
    """Internal club and committee activities that count as volunteer hours."""

    INTERNAL_WORKSHOP = "internal_workshop"
    COMMITTEE_MEETING = "committee_meeting"
    CLUB_TASK = "club_task"  # a task or contribution for the club (design, logistics ...)
    OTHER = "other"


class ClubActivity(TimestampMixin, Base):
    """An internal club or committee activity (not a public event), recorded by the club's
    president / vice president or a committee leader. Every participant is credited with
    hours that count toward their volunteer hours, like a volunteering event.
    `club_id` and `committee_id` are logical references to the Club service."""

    __tablename__ = "club_activities"

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    committee_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    committee_name: Mapped[str] = mapped_column(String(100), default="", server_default="")
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[ActivityKind] = mapped_column(enum_column_type(ActivityKind, "activity_kind"))
    activity_date: Mapped[date] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_by_user_id: Mapped[int] = mapped_column(Integer)

    credits: Mapped[list["ActivityCredit"]] = relationship(
        back_populates="activity", cascade="all, delete-orphan", lazy="selectin"
    )


class ActivityCredit(TimestampMixin, Base):
    """Hours credited to one member for a club activity."""

    __tablename__ = "activity_credits"

    id: Mapped[int] = mapped_column(primary_key=True)
    activity_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("club_activities.id"), ondelete="CASCADE"), index=True
    )
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    hours: Mapped[float] = mapped_column(Float)

    activity: Mapped[ClubActivity] = relationship(back_populates="credits")

    __table_args__ = (UniqueConstraint("activity_id", "user_id", name="uq_activity_credits_user"),)


class CheckInStaff(TimestampMixin, Base):
    """A club member assigned to an event's check-in team: they can run the event's
    check-in tool (scan, type codes, start a kiosk) from their own device, without being
    a club organiser. `user_id` and `club_id` are logical references to the Club service."""

    __tablename__ = "checkin_staff"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    club_id: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    added_by_user_id: Mapped[int] = mapped_column(Integer)

    __table_args__ = (UniqueConstraint("event_id", "user_id", name="uq_checkin_staff_event_user"),)


class KioskSession(TimestampMixin, Base):
    """A self check-in kiosk for one event (a shared tablet or laptop at the entrance).

    The device holds a random token; only its SHA-256 hash is stored. The token works
    only on the /kiosk endpoints, only for this event, and stops working when the event
    ends or the session is ended.
    """

    __tablename__ = "kiosk_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    club_id: Mapped[int] = mapped_column(Integer)
    club_name: Mapped[str] = mapped_column(String(150))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(60), default="", server_default="")
    created_by_user_id: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_in_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
