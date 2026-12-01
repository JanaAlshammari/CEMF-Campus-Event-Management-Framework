"""Bookable resource model: venues (rooms, halls, labs) and equipment."""

from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from services.resource_service.database import Base
from shared.database import TimestampMixin
from shared.enums import enum_column_type


class ResourceType(StrEnum):
    """Kinds of bookable resources. Everything except `equipment` is a venue."""

    ROOM = "room"
    HALL = "hall"
    LAB = "lab"
    EQUIPMENT = "equipment"
    OTHER = "other"


class Resource(TimestampMixin, Base):
    """A campus resource that can be booked for events.

    Venues (rooms, halls, labs, other spaces) are booked whole: `quantity` is always 1.
    Equipment has a `quantity` in stock (e.g. 6 projectors) and each booking takes
    some of them for its time slot.
    "Removing" a resource deactivates it so past booking history is kept.
    """

    __tablename__ = "resources"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    resource_type: Mapped[ResourceType] = mapped_column(
        enum_column_type(ResourceType, "resource_type")
    )
    description: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (
        Index("uq_resources_name_lower", func.lower(name), unique=True),
        CheckConstraint("capacity IS NULL OR capacity > 0", name="capacity_positive"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    @property
    def is_venue(self) -> bool:
        """Rooms, halls, labs and other spaces (booked whole)."""
        return self.resource_type != ResourceType.EQUIPMENT
