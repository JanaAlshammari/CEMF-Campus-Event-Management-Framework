"""Check-in, attendance and certificate schemas."""

import re
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from services.attendance_service.models import (
    ActivityKind,
    CertificateStatus,
    CheckInMethod,
    EmailStatus,
)


class VolunteerEntry(BaseModel):
    """Volunteer hours from one source: a volunteering event the student checked in to,
    or an internal club / committee activity they were credited for."""

    kind: Literal["event", "activity"] = "event"
    event_id: int | None = None
    activity_id: int | None = None
    activity_kind: ActivityKind | None = None
    club_id: int
    title: str
    start_time: datetime
    end_time: datetime
    hours: float
    checked_in_at: datetime


class VolunteerSummary(BaseModel):
    """A student's volunteer hours: the sum of the hours of every volunteering event they
    checked in to (cancelled events don't count)."""

    user_id: int
    total_hours: float
    events: list[VolunteerEntry] = Field(description="Newest first")


class VolunteerRecord(BaseModel):
    """Admin only: a student credited with a volunteering event's hours (includes the
    National ID for the national volunteering platform)."""

    user_id: int
    student_name: str
    email: str
    national_id: str | None
    university_id: str | None
    source: Literal["event", "activity"] = "event"
    event_id: int | None = None
    activity_id: int | None = None
    event_title: str = Field(description="The event, or the internal activity's title")
    club_id: int
    club_name: str
    event_start: datetime
    checked_in_at: datetime
    hours: float


class VolunteerStudentTotal(BaseModel):
    """Admin only: one student's volunteering in the report."""

    user_id: int
    student_name: str
    email: str
    national_id: str | None
    university_id: str | None
    events: int
    hours: float


class VolunteerReport(BaseModel):
    """Admin only: volunteering for an event, a club or all clubs (optionally a term)."""

    total_hours: float
    record_count: int
    student_count: int
    event_count: int
    missing_national_id: int = Field(description="Students with no National ID on file")
    students: list[VolunteerStudentTotal] = Field(description="Most hours first")
    records: list[VolunteerRecord] = Field(description="Oldest event first")


# How each term is printed on the certificates
SEMESTER_NAMES = {"first": "الفصل الدراسي الأول", "second": "الفصل الدراسي الثاني"}
_YEAR = re.compile(r"^\s*(\d{2}|\d{4})\s*[-/–]\s*(\d{2}|\d{4})\s*$")
_SINGLE_YEAR = re.compile(r"^\s*(\d{2}|\d{4})\s*$")


def normalize_academic_year(value: str) -> str:
    """Normalise "2026-2027", "26-27", "2026/27" or "27" (the year it ends) to "2026-2027"."""

    def full(part: str) -> int:
        return 2000 + int(part) if len(part) == 2 else int(part)

    match = _YEAR.match(value)
    if match:
        start, end = full(match.group(1)), full(match.group(2))
    elif _SINGLE_YEAR.match(value):
        end = full(value.strip())
        start = end - 1
    else:
        raise ValueError("Academic year must look like 2026-2027 or 26-27")
    if end != start + 1 or not 2000 <= start <= 2098:
        raise ValueError("An academic year spans two consecutive years, e.g. 2026-2027")
    return f"{start}-{end}"


def term_label_for(semester: str, academic_year: str) -> str:
    """The printed term name, e.g. "الفصل الدراسي الأول 2026-2027"."""
    return f"{SEMESTER_NAMES[semester]} {normalize_academic_year(academic_year)}"


class TermIssue(BaseModel):
    """Issue end-of-term volunteering certificates for a term that has ended.

    Give `semester` + `academic_year` (the label is built from them, e.g. "الفصل الدراسي
    الأول 2026-2027"), or a ready `term_label`."""

    semester: Literal["first", "second"] | None = Field(
        default=None, description="first (الأول) or second (الثاني)"
    )
    academic_year: str | None = Field(
        default=None,
        max_length=20,
        description='e.g. "2026-2027" or "26-27" (stored as 2026-2027)',
    )
    term_label: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
        | None
    ) = Field(default=None, description="Built from semester + academic_year when they're given")
    start_time: AwareDatetime = Field(description="Volunteering events starting from")
    end_time: AwareDatetime = Field(description="... and before (the term has ended)")

    @model_validator(mode="after")
    def _order(self) -> Self:
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        if self.semester is not None or self.academic_year is not None:
            if self.semester is None or not self.academic_year:
                raise ValueError("Choose both the term (first / second) and the academic year")
            self.term_label = term_label_for(self.semester, self.academic_year)
        elif not self.term_label:
            raise ValueError("Choose the term (first / second) and the academic year")
        return self


class TermClub(BaseModel):
    """A club on an end-of-term certificate, with the hours volunteered for it."""

    id: int
    name: str
    hours: float


class TermCertificateOut(BaseModel):
    """An end-of-term volunteering certificate, as its owner sees it."""

    certificate_uid: str
    term_label: str
    period_start: datetime
    period_end: datetime
    college_name: str
    college_name_ar: str
    clubs: list[TermClub]
    volunteer_hours: float
    event_count: int
    status: CertificateStatus
    issued_at: datetime | None
    download_url: str
    verify_url: str


class TermCertificateAdminOut(TermCertificateOut):
    """An end-of-term certificate in the admin's / reviewer's list."""

    user_id: int
    student_name: str
    is_published: bool
    published_at: datetime | None
    email_status: EmailStatus
    preview_url: str


class TermPublish(BaseModel):
    """Publish end-of-term certificates: the student can then see and download them, and
    gets them by email. Club presidents / vice presidents give their `club_id` (only
    certificates that include their club); admins can leave it out."""

    club_id: int | None = None
    certificate_uids: list[str] = Field(min_length=1, max_length=500)


class TermPublishResult(BaseModel):
    """What publishing did."""

    published: int
    already_published: int


class TermOut(BaseModel):
    """A term that end-of-term certificates were prepared for (Volunteer reports' term
    picker)."""

    term_label: str
    start_time: datetime
    end_time: datetime = Field(description="Exclusive: the day after the term's last day")
    certificates: int
    published: int


class TermIssueResult(BaseModel):
    """What issuing a term's certificates did."""

    created: int
    updated: int = Field(description="Already issued for this term: hours and PDF refreshed")
    students: int
    certificates: list[TermCertificateAdminOut]


class CertificateVerification(BaseModel):
    """Public answer to "is this certificate genuine?" (no contact details)."""

    valid: bool = True
    certificate_uid: str
    kind: Literal["attendance", "term"]
    student_name: str
    title: str = Field(description="The event (attendance) or the term (volunteering)")
    club_names: list[str]
    college_name: str
    college_name_ar: str
    event_date: datetime | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None
    volunteer_hours: float | None = None
    issued_at: datetime | None


class ActivityCreate(BaseModel):
    """Record an internal club / committee activity and credit its participants."""

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
    kind: ActivityKind
    committee_id: int | None = Field(
        default=None, description="Required for committee leaders (one of their committees)"
    )
    activity_date: date
    hours: float = Field(ge=0.5, le=24, multiple_of=0.5, description="Credited to each participant")
    participant_ids: list[int] = Field(min_length=1, max_length=200)
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


class ActivityParticipant(BaseModel):
    """A member credited for an activity."""

    user_id: int
    full_name: str | None
    hours: float


class ActivityOut(BaseModel):
    """An internal club / committee activity."""

    id: int
    club_id: int
    committee_id: int | None
    committee_name: str
    title: str
    kind: ActivityKind
    activity_date: date
    notes: str
    hours: float = Field(description="Hours credited to each participant")
    participants: list[ActivityParticipant]
    total_hours: float
    created_by_user_id: int
    created_by_name: str | None
    created_at: datetime
    can_delete: bool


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
    kiosk_count: int = 0
    last_check_in_at: datetime | None


# ---------------------------------------------------------------- check-in team


class CheckInAccessOut(BaseModel):
    """What the caller may do with an event's check-in."""

    event_id: int
    can_check_in: bool = Field(description="Organiser or member of the check-in team")
    is_organiser: bool = Field(description="May also manage the team and issue certificates")
    is_staff: bool = Field(description="On the event's check-in team")


class StaffAdd(BaseModel):
    """Club members to add to the event's check-in team (e.g. a whole committee)."""

    user_ids: list[int] = Field(min_length=1, max_length=100)


class StaffOut(BaseModel):
    """A member of the check-in team."""

    user_id: int
    full_name: str | None
    added_at: datetime


class AssignmentOut(BaseModel):
    """An event where the caller is on the check-in team."""

    event_id: int
    club_id: int
    title: str
    start_time: datetime
    end_time: datetime
    location: str
    is_open: bool


# ---------------------------------------------------------------- kiosk


class KioskStart(BaseModel):
    """Optional name for the kiosk device, e.g. "Main door tablet"."""

    label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""


class KioskSessionOut(BaseModel):
    """An active kiosk of an event."""

    id: int
    event_id: int
    label: str
    created_by_user_id: int
    created_by_name: str | None = None
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None
    check_in_count: int


class KioskStarted(KioskSessionOut):
    """A new kiosk. `token` is shown only once; the device sends it as `X-Kiosk-Token`."""

    token: str


class KioskInfo(BaseModel):
    """What the kiosk screen shows."""

    event_id: int
    title: str
    club_name: str
    location: str
    start_time: datetime
    end_time: datetime
    volunteer_hours: float | None
    is_open: bool
    opens_at: datetime
    checked_in: int
    registered: int
    label: str


class KioskCheckInRequest(BaseModel):
    """Check in by email, university ID or National ID (`identifier`), or by picking a
    result of a name search (`registration_id`)."""

    identifier: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None = (
        None
    )
    registration_id: int | None = None

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if bool(self.identifier) == (self.registration_id is not None):
            raise ValueError("Send either identifier or registration_id")
        return self


class KioskSearch(BaseModel):
    """Find a registered attendee by name (at least 3 letters)."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=100)]


class KioskMatch(BaseModel):
    """A name search result. Only a short name and a masked email are shown."""

    registration_id: int
    display_name: str = Field(description='First name and last initial, e.g. "Noura A."')
    email_hint: str = Field(description='Masked email, e.g. "n•••@example.edu"')
    checked_in: bool


class KioskCheckInOut(BaseModel):
    """The kiosk's welcome screen."""

    status: Literal["checked_in", "already_checked_in"]
    first_name: str
    display_name: str
    checked_in_at: datetime
    late: bool
    volunteer_hours: float | None = Field(
        description="Volunteer hours credited for this event (volunteering events only)"
    )
    certificate: bool = Field(description="A certificate of attendance was issued")
    checked_in_count: int


class Registrant(BaseModel):
    """A confirmed registration, from the Registration service (internal)."""

    registration_id: int
    user_id: int
    ticket_code: str
    checked_in_at: datetime | None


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
    college_name: str = ""
    college_name_ar: str = ""
    verify_url: str = ""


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
    published: int = Field(default=0, description="Certificates released to students now")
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
    published: bool = False


class EventCertificatesOut(BaseModel):
    """Organiser view of an event's certificates."""

    event_id: int
    event_ended: bool
    finalized_at: datetime | None
    attendees: int
    emailed: int
    failed: int
    published: int = 0
    rows: list[EventCertificateRow]
