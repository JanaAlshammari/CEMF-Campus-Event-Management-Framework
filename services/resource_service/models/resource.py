"""Bookable resource model (rooms, halls, labs, equipment)."""

from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from services.resource_service.database import Base
from shared.database import TimestampMixin
from shared.enums import enum_column_type


class ResourceType(StrEnum):
    """Kinds of bookable resources."""

    ROOM = "room"
    HALL = "hall"
    LAB = "lab"
    EQUIPMENT = "equipment"
    OTHER = "other"


class Resource(TimestampMixin, Base):
    """A campus resource that can be booked for events.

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
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (
        Index("uq_resources_name_lower", func.lower(name), unique=True),
        CheckConstraint("capacity IS NULL OR capacity > 0", name="capacity_positive"),
    )
