"""Event and event-booking schemas."""

from datetime import datetime, timedelta
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from services.event_service.models import EventMode, EventStatus
from shared.schemas import ORMModel

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
]
Location = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
Capacity = Annotated[int, Field(gt=0, le=100_000)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


def _check_meeting_url(value: str | None) -> str | None:
    """Meeting links must be http(s) addresses; "" clears the link."""
    if value is None or value == "":
        return None
    if not (value.startswith("https://") or value.startswith("http://")) or " " in value:
        raise ValueError("Enter the full meeting link, e.g. https://meet.example.com/abc")
    return value


MeetingUrl = Annotated[
    str | None,
    StringConstraints(strip_whitespace=True, max_length=500),
    AfterValidator(_check_meeting_url),
]

VolunteerHours = Annotated[
    float,
    Field(
        ge=0.5,
        le=24,
        multiple_of=0.5,
        description="Volunteering events only: hours credited to each checked-in student",
    ),
]


class EventCreate(BaseModel):
    """A new event. All fields are required; times need a timezone offset."""

    club_id: int
    title: Title
    description: Description
    location: Location
    start_time: AwareDatetime
    end_time: AwareDatetime
    capacity: Capacity | None = Field(
        default=None, description="Seat limit; required in person, optional online (unlimited)"
    )
    volunteer_hours: VolunteerHours | None = None
    mode: EventMode = EventMode.IN_PERSON
    meeting_url: MeetingUrl = Field(
        default=None, description="Online events: the meeting link (required for them)"
    )

    @model_validator(mode="after")
    def _end_after_start(self) -> Self:
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        if self.mode == EventMode.ONLINE and not self.meeting_url:
            raise ValueError("Online events need a meeting link")
        if self.mode == EventMode.IN_PERSON:
            self.meeting_url = None
            if self.capacity is None:
                raise ValueError("In-person events need a capacity (seats)")
        return self


class EventUpdate(BaseModel):
    """Edit an event; only provided fields change (the club can't be changed).
    `capacity: null` makes an online event unlimited.
    `volunteer_hours: null` makes it a regular (non-volunteering) event again."""

    title: Title | None = None
    description: Description | None = None
    location: Location | None = None
    start_time: AwareDatetime | None = None
    end_time: AwareDatetime | None = None
    capacity: Capacity | None = None
    volunteer_hours: VolunteerHours | None = None
    mode: EventMode | None = None
    meeting_url: MeetingUrl = None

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
    capacity: int | None = Field(description="Seat limit (null: unlimited)")
    volunteer_hours: float | None = Field(description="Set on volunteering events")
    mode: EventMode = EventMode.IN_PERSON
    has_meeting_link: bool = Field(
        default=False,
        description="Online events: GET /events/{id}/meeting-link gives the link to "
        "organisers and registered students",
    )
    status: EventStatus
    created_by_user_id: int
    published_at: datetime | None
    cancelled_at: datetime | None
    cancellation_reason: str | None
    created_at: datetime
    has_ended: bool


class MeetingLinkOut(BaseModel):
    """The meeting link of an online event."""

    event_id: int
    meeting_url: str


class EventLookup(BaseModel):
    """Events to look up by id (internal)."""

    event_ids: list[int] = Field(max_length=1000)


DEFAULT_BUFFER = timedelta(minutes=30)
MAX_BUFFER = timedelta(hours=6)


class EventBookingCreate(BaseModel):
    """Request a venue or equipment for the event.

    The booked slot runs from `start_time` (setup) to `end_time` (clean-up / teardown)
    and must cover the event; each side can add at most 6 hours. Without times, the slot
    starts 30 minutes before the event and ends 30 minutes after it. `quantity` is the
    number of units of a piece of equipment (always 1 for a venue).
    """

    resource_id: int
    quantity: int = Field(default=1, ge=1, le=10_000)
    start_time: AwareDatetime | None = Field(default=None, description="Setup starts")
    end_time: AwareDatetime | None = Field(default=None, description="Clean-up ends")
    notes: Notes | None = None


class BookingInfo(BaseModel):
    """A resource booking as returned by the Resource service."""

    model_config = ConfigDict(extra="ignore")

    id: int
    resource_id: int
    resource_name: str
    resource_type: str | None = None
    resource_location: str = ""
    event_id: int
    club_id: int | None = None
    start_time: datetime
    end_time: datetime
    quantity: int = 1
    status: str = Field(description="pending, confirmed (approved), rejected or cancelled")
    notes: str | None
    created_at: datetime
    cancelled_at: datetime | None
    decided_at: datetime | None = None
    decision_note: str | None = None


class ClubBookingOut(BookingInfo):
    """One of a club's bookings, with the event it is for."""

    event_title: str | None
    event_start_time: datetime | None
    event_end_time: datetime | None
    event_status: str | None
