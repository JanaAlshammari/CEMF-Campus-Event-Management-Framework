"""Resource, availability and booking schemas."""

from datetime import datetime
from typing import Annotated, Self

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

from services.resource_service.models import BookingStatus, ResourceType
from shared.schemas import ORMModel

ResourceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)
]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class ResourceCreate(BaseModel):
    """Admin adds a bookable resource."""

    name: ResourceName
    resource_type: ResourceType
    description: LongText = ""
    location: ShortText = ""
    capacity: int | None = Field(default=None, gt=0, le=100_000)


class ResourceUpdate(BaseModel):
    """Admin edits a resource; only provided fields change."""

    name: ResourceName | None = None
    resource_type: ResourceType | None = None
    description: LongText | None = None
    location: ShortText | None = None
    capacity: int | None = Field(default=None, gt=0, le=100_000)
    is_active: bool | None = None


class ResourceOut(ORMModel):
    """A bookable resource."""

    id: int
    name: str
    resource_type: ResourceType
    description: str
    location: str
    capacity: int | None
    is_active: bool
    created_at: datetime


class TimeWindow(BaseModel):
    """A time range; timezone offsets are required (e.g. ``2026-12-01T10:00:00+03:00``)."""

    start_time: AwareDatetime
    end_time: AwareDatetime

    @model_validator(mode="after")
    def _end_after_start(self) -> Self:
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class BusySlot(BaseModel):
    """A period during which a resource is already booked."""

    start_time: datetime
    end_time: datetime


class AvailabilityOut(BaseModel):
    """Availability of one resource in a requested window."""

    resource_id: int
    start_time: datetime
    end_time: datetime
    is_available: bool
    busy: list[BusySlot]


class BookingCreate(TimeWindow):
    """Internal: the Event service books a resource for an event."""

    resource_id: int
    event_id: int
    club_id: int
    booked_by_user_id: int
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None


class BookingOut(ORMModel):
    """A resource booking."""

    id: int
    resource_id: int
    resource_name: str
    event_id: int
    club_id: int
    booked_by_user_id: int
    start_time: datetime
    end_time: datetime
    status: BookingStatus
    notes: str | None
    created_at: datetime
    cancelled_at: datetime | None


class CancelResult(BaseModel):
    """Result of a cascading cancellation."""

    cancelled: int
