"""Resource booking model with a database-level guarantee against double-booking."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.resource_service.database import Base, table_ref
from services.resource_service.models.resource import Resource
from shared.database import TimestampMixin
from shared.enums import enum_column_type


class BookingStatus(StrEnum):
    """Lifecycle of a booking. Cancelled bookings free the time slot."""

    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


class ResourceBooking(TimestampMixin, Base):
    """A resource reserved for an event's time window.

    `event_id`, `club_id` and `booked_by_user_id` are logical references to
    other services (no cross-service foreign keys).
    """

    __tablename__ = "resource_bookings"

    id: Mapped[int] = mapped_column(primary_key=True)
    resource_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("resources.id"), ondelete="RESTRICT"), index=True
    )
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    booked_by_user_id: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[BookingStatus] = mapped_column(
        enum_column_type(BookingStatus, "booking_status"), default=BookingStatus.CONFIRMED
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    resource: Mapped[Resource] = relationship()

    __table_args__ = (
        CheckConstraint("end_time > start_time", name="time_order"),
        Index("ix_resource_bookings_resource_time", "resource_id", "start_time"),
    )


# No two CONFIRMED bookings of the same resource may overlap in time.
# PostgreSQL checks this on every insert/update, so even simultaneous requests
# can never double-book. '[)' means a booking ending at 10:00 doesn't clash
# with one starting at 10:00.
ResourceBooking.__table__.append_constraint(
    ExcludeConstraint(
        (ResourceBooking.__table__.c.resource_id, "="),
        (
            func.tstzrange(
                ResourceBooking.__table__.c.start_time,
                ResourceBooking.__table__.c.end_time,
                "[)",
            ),
            "&&",
        ),
        name="ex_resource_bookings_no_overlap",
        using="gist",
        where=text("status = 'confirmed'"),
    )
)
