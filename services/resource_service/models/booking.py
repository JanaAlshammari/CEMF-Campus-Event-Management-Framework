"""Resource booking model with a database-level guarantee against double-booking."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.resource_service.database import Base, table_ref
from services.resource_service.models.resource import Resource
from shared.database import TimestampMixin
from shared.enums import enum_column_type


class BookingStatus(StrEnum):
    """Lifecycle of a booking request.

    Clubs' requests start as `pending`; an admin approves them (`confirmed`, shown as
    *Approved*) or rejects them. Only confirmed bookings hold the time slot (and the
    equipment); cancelled or rejected ones free it.
    """

    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


ACTIVE_STATUSES = (BookingStatus.PENDING, BookingStatus.CONFIRMED)


class ResourceBooking(TimestampMixin, Base):
    """A resource requested for an event, for a time slot of its own.

    The slot (`start_time` to `end_time`) covers the event plus the time needed to
    set up before and to clean up after, so the same room or equipment can be used
    again by another event as soon as the slot ends. `quantity` is how many units of
    a piece of equipment are needed (always 1 for venues).

    `event_id`, `club_id`, `booked_by_user_id` and `decided_by_user_id` are logical
    references to other services (no cross-service foreign keys).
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
        enum_column_type(BookingStatus, "booking_status"), default=BookingStatus.PENDING
    )
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # True when the resource is booked whole (a venue, or equipment with a single unit);
    # the database then refuses any overlapping confirmed booking of it.
    is_exclusive: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    resource: Mapped[Resource] = relationship()

    __table_args__ = (
        CheckConstraint("end_time > start_time", name="time_order"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        Index("ix_resource_bookings_resource_time", "resource_id", "start_time"),
        Index("ix_resource_bookings_status_start", "status", "start_time"),
    )


# No two CONFIRMED exclusive bookings of the same resource may overlap in time
# (venues, and equipment with a single unit). PostgreSQL checks this on every
# insert/update, so even simultaneous requests can never double-book. '[)' means a
# booking ending at 10:00 doesn't clash with one starting at 10:00. Equipment with
# several units is checked in the service (under a row lock) against its quantity.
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
        where=text("status = 'confirmed' AND is_exclusive"),
    )
)
