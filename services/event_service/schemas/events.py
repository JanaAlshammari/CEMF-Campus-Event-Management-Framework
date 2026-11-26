"""Event and event-booking schemas."""

from datetime import datetime
from typing import Annotated, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from services.event_service.models import EventStatus
from shared.schemas import ORMModel

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
]
Location = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
Capacity = Annotated[int, Field(gt=0, le=100_000)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class EventCreate(BaseModel):
    """A new event. All fields are required; times need a timezone offset."""

    club_id: int
    title: Title
    description: Description
    location: Location
    start_time: AwareDatetime
    end_time: AwareDatetime
    capacity: Capacity

    @model_validator(mode="after")
    def _end_after_start(self) -> Self:
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class EventUpdate(BaseModel):
    """Edit an event; only provided fields change (the club can't be changed)."""

    title: Title | None = None
    description: Description | None = None
    location: Location | None = None
    start_time: AwareDatetime | None = None
    end_time: AwareDatetime | None = None
    capacity: Capacity | None = None

    @model_validator(mode="after")
    def _end_after_start(self) -> Self:
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class EventCancel(BaseModel):
    """Optional reason shown to registered students."""

    reason: Notes | None = None


class EventOut(ORMModel):
    """An event as returned by the API."""

    id: int
    club_id: int
    title: str
    description: str
    location: str
    start_time: datetime
    end_time: datetime
    capacity: int
    status: EventStatus
    created_by_user_id: int
    published_at: datetime | None
    cancelled_at: datetime | None
    cancellation_reason: str | None
    created_at: datetime
    has_ended: bool


class EventBookingCreate(BaseModel):
    """Book a resource for the event's whole time window."""

    resource_id: int
    notes: Notes | None = None


class BookingInfo(BaseModel):
    """A resource booking as returned by the Resource service."""

    model_config = ConfigDict(extra="ignore")

    id: int
    resource_id: int
    resource_name: str
    event_id: int
    start_time: datetime
    end_time: datetime
    status: str
    notes: str | None
    created_at: datetime
    cancelled_at: datetime | None
