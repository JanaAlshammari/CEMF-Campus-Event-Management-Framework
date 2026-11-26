"""Registration, ticket and seat-availability schemas."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from services.registration_service.models import CancelReason, RegistrationStatus


class RegistrationCreate(BaseModel):
    """A student registers for a published event."""

    event_id: int


class TicketBrief(BaseModel):
    """Ticket summary embedded in a registration."""

    ticket_code: str
    is_valid: bool
    checked_in_at: datetime | None


class RegistrationOut(BaseModel):
    """A registration with its ticket summary."""

    id: int
    event_id: int
    club_id: int
    user_id: int
    status: RegistrationStatus
    created_at: datetime
    cancelled_at: datetime | None
    cancel_reason: CancelReason | None
    ticket: TicketBrief


class AttendeeOut(RegistrationOut):
    """A registration as seen by organisers, with the student's name and email."""

    student_name: str | None
    student_email: str | None
    university_id: str | None


class TicketOut(TicketBrief):
    """A full ticket, including its QR code as a PNG data URI for <img src>."""

    registration_id: int
    event_id: int
    qr_png_data_uri: str = Field(description="data:image/png;base64,... encoding ticket_code")


class SeatsOut(BaseModel):
    """Seat availability of an event."""

    event_id: int
    capacity: int
    registered: int
    seats_left: int
    is_full: bool


class CapacityCheck(BaseModel):
    """Internal: can the event's capacity be lowered to this value?"""

    capacity: int = Field(gt=0)


class CapacityCheckOut(BaseModel):
    """Internal: result of a successful capacity check."""

    event_id: int
    capacity: int
    registered: int


class CancelResult(BaseModel):
    """Result of a cascading cancellation."""

    cancelled: int


class TicketCheckIn(BaseModel):
    """Internal: the Attendance service asks to check a ticket in for an event."""

    ticket_code: str = Field(min_length=1, max_length=40)
    event_id: int


class TicketCheckResult(StrEnum):
    """Outcome of a check-in attempt (machine-readable reason)."""

    ACCEPTED = "accepted"
    ALREADY_CHECKED_IN = "already_checked_in"
    WRONG_EVENT = "wrong_event"
    CANCELLED = "cancelled"
    NOT_FOUND = "not_found"


class TicketCheckOut(BaseModel):
    """Internal: result of a check-in attempt.

    Always returned with HTTP 200 so the caller gets the reason as data.
    Student details are only included when the ticket belongs to this event.
    """

    result: TicketCheckResult
    message: str
    ticket_code: str
    registration_id: int | None = None
    user_id: int | None = None
    checked_in_at: datetime | None = None
