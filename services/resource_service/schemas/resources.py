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
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Quantity = Annotated[int, Field(ge=1, le=10_000)]

VENUE_QUANTITY = "Venues are booked whole, so their quantity is always 1"


class ResourceCreate(BaseModel):
    """Admin adds a venue (room, hall, lab, other) or equipment with a quantity in stock."""

    name: ResourceName
    resource_type: ResourceType
    description: LongText = ""
    location: ShortText = ""
    capacity: int | None = Field(default=None, gt=0, le=100_000)
    quantity: Quantity = Field(default=1, description="Units in stock (equipment only)")

    @model_validator(mode="after")
    def _venues_are_single(self) -> Self:
        if self.resource_type != ResourceType.EQUIPMENT and self.quantity != 1:
            raise ValueError(VENUE_QUANTITY)
        return self


class ResourceUpdate(BaseModel):
    """Admin edits a resource; only provided fields change."""

    name: ResourceName | None = None
    resource_type: ResourceType | None = None
    description: LongText | None = None
    location: ShortText | None = None
    capacity: int | None = Field(default=None, gt=0, le=100_000)
    quantity: Quantity | None = None
    is_active: bool | None = None


class ResourceOut(ORMModel):
    """A bookable resource. `available_quantity` is set when a time window was given."""

    id: int
    name: str
    resource_type: ResourceType
    is_venue: bool
    description: str
    location: str
    capacity: int | None
    quantity: int
    is_active: bool
    created_at: datetime
    available_quantity: int | None = None


class TimeWindow(BaseModel):
    """A time range; timezone offsets are required (e.g. ``2026-12-01T10:00:00+03:00``)."""

    start_time: AwareDatetime
    end_time: AwareDatetime

    @model_validator(mode="after")
    def _end_after_start(self) -> Self:
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class RescheduleWindow(TimeWindow):
    """The event's new time. With its previous time too, every booking keeps its own
    setup and clean-up time around the event; without it, bookings take the new window."""

    previous_start_time: AwareDatetime | None = None
    previous_end_time: AwareDatetime | None = None


class BusySlot(BaseModel):
    """A booking (approved or still pending) during a requested window."""

    start_time: datetime
    end_time: datetime
    quantity: int = 1
    status: BookingStatus = BookingStatus.CONFIRMED
    club_id: int | None = None
    event_id: int | None = None


class AvailabilityOut(BaseModel):
    """Availability of one resource in a requested window."""

    resource_id: int
    start_time: datetime
    end_time: datetime
    total_quantity: int
    available_quantity: int = Field(description="Units free for the whole window")
    is_available: bool = Field(description="At least the requested quantity is free")
    busy: list[BusySlot] = Field(description="Approved bookings overlapping the window")
    pending: list[BusySlot] = Field(description="Requests still waiting for approval")


class ScheduleItem(BaseModel):
    """A resource and its bookings (approved and pending) during a window."""

    resource: ResourceOut
    available_quantity: int
    slots: list[BusySlot]


class BookingCreate(TimeWindow):
    """Internal: the Event service requests a resource for an event.

    The window covers setup, the event and clean-up. Requests wait for an admin's
    approval unless `auto_approve` is set (the requester is an admin).
    """

    resource_id: int
    event_id: int
    club_id: int
    booked_by_user_id: int
    quantity: Quantity = 1
    notes: Note | None = None
    auto_approve: bool = False


class BookingDecision(BaseModel):
    """Admin's optional note to the club (e.g. why a request was rejected)."""

    note: Note | None = None


class BookingOut(ORMModel):
    """A resource booking request and its status."""

    id: int
    resource_id: int
    resource_name: str
    resource_type: ResourceType
    resource_location: str
    event_id: int
    club_id: int
    booked_by_user_id: int
    start_time: datetime
    end_time: datetime
    quantity: int
    status: BookingStatus
    notes: str | None
    created_at: datetime
    cancelled_at: datetime | None
    decided_at: datetime | None
    decided_by_user_id: int | None
    decision_note: str | None


class CancelResult(BaseModel):
    """Result of a cascading cancellation."""

    cancelled: int
