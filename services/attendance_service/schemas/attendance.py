"""Check-in, attendance and certificate schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from services.attendance_service.models import CertificateStatus, CheckInMethod, EmailStatus


class CheckInRequest(BaseModel):
    """A scanned QR code or a manually typed ticket code."""

    ticket_code: str = Field(min_length=1, max_length=40)
    method: CheckInMethod = CheckInMethod.QR


class CheckInOut(BaseModel):
    """A successful check-in, shown on the scanner screen."""

    attendance_id: int
    user_id: int
    student_name: str | None
    university_id: str | None
    ticket_code: str
    method: CheckInMethod
    checked_in_at: datetime
    late: bool = Field(description="Checked in after the certificate threshold")
    certificate_status: CertificateStatus | None
    checked_in_count: int


class CheckInStateOut(BaseModel):
    """Whether check-in is open for an event."""

    event_id: int
    is_open: bool
    opened_at: datetime | None
    closed_at: datetime | None
    opens_at: datetime = Field(description="Earliest time organisers can open check-in")
    closes_at: datetime = Field(description="Check-ins are accepted until the event ends")


class CheckInSummary(CheckInStateOut):
    """Live counters for organisers."""

    checked_in: int
    registered: int
    qr_count: int
    manual_count: int
    last_check_in_at: datetime | None


class AttendanceOut(BaseModel):
    """One attendee in the organiser's check-in list."""

    id: int
    user_id: int
    student_name: str | None
    university_id: str | None
    ticket_code: str
    method: CheckInMethod
    checked_in_at: datetime
    certificate_status: CertificateStatus | None


class CertificateOut(BaseModel):
    """A certificate as listed to its owner."""

    model_config = ConfigDict(from_attributes=True)

    certificate_uid: str
    event_id: int
    event_title: str
    club_name: str
    event_start: datetime
    status: CertificateStatus
    issued_at: datetime | None
    download_url: str


class TicketCheck(BaseModel):
    """Result of the Registration service's ticket check-in (internal endpoint)."""

    model_config = ConfigDict(extra="ignore")

    result: str
    message: str
    ticket_code: str
    registration_id: int | None = None
    user_id: int | None = None
    checked_in_at: datetime | None = None


class IssueResult(BaseModel):
    """What the post-event "issue & email certificates" action queued."""

    event_id: int
    attendees: int = Field(description="Students who checked in")
    queued: int = Field(description="Certificates being rendered and emailed now")
    already_emailed: int
    skipped_late: int = Field(description="Checked in after the attendance threshold")
    finalized_at: datetime


class EventCertificateRow(BaseModel):
    """Certificate and email status of one attendee."""

    user_id: int
    student_name: str | None
    email: str | None
    checked_in_at: datetime
    eligible: bool
    certificate_uid: str | None
    certificate_status: CertificateStatus | None
    email_status: EmailStatus | None
    emailed_at: datetime | None
    email_error: str | None


class EventCertificatesOut(BaseModel):
    """Organiser view of an event's certificates."""

    event_id: int
    event_ended: bool
    finalized_at: datetime | None
    attendees: int
    emailed: int
    failed: int
    rows: list[EventCertificateRow]
