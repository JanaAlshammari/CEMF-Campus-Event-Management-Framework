"""Volunteer hours, calculated from attendance and internal club activities.

A student is credited with an event's `volunteer_hours` (set by its organisers in the
Event service) once they have checked in to it. The hours are looked up live, so a
correction by the organisers shows up straight away; cancelled events don't count.
Hours credited for internal club / committee activities (committee meetings, internal
workshops, club tasks) are added to them.
"""

import csv
import io
import re
from datetime import datetime, time, timedelta, timezone
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.attendance_service.models import ActivityCredit, Attendance, ClubActivity
from services.attendance_service.schemas.attendance import (
    VolunteerEntry,
    VolunteerRecord,
    VolunteerReport,
    VolunteerStudentTotal,
    VolunteerSummary,
)
from services.attendance_service.services.certificate_design import local_time
from shared.clients import ClubGateway, EventGateway
from shared.errors import BadRequestError, NotFoundError


def activity_start(activity: ClubActivity) -> datetime:
    """An activity's date as a UTC datetime (midday, so the day is the same everywhere)."""
    return datetime.combine(activity.activity_date, time(9, 0), tzinfo=timezone.utc)


def volunteer_summary(db: Session, event_gw: EventGateway, user_id: int) -> VolunteerSummary:
    """Total volunteer hours of a student, with the events they come from."""
    rows = db.execute(
        select(Attendance.event_id, Attendance.checked_in_at).where(Attendance.user_id == user_id)
    ).all()
    events = event_gw.lookup_events([event_id for event_id, _ in rows])
    entries = []
    for event_id, checked_in_at in rows:
        event = events.get(event_id)
        if event is None or event.volunteer_hours is None or event.status == "cancelled":
            continue
        entries.append(
            VolunteerEntry(
                event_id=event.id,
                club_id=event.club_id,
                title=event.title,
                start_time=event.start_time,
                end_time=event.end_time,
                hours=event.volunteer_hours,
                checked_in_at=checked_in_at,
            )
        )
    for credit, activity in db.execute(
        select(ActivityCredit, ClubActivity)
        .join(ClubActivity, ClubActivity.id == ActivityCredit.activity_id)
        .where(ActivityCredit.user_id == user_id)
    ).all():
        day = activity_start(activity)
        entries.append(
            VolunteerEntry(
                kind="activity",
                activity_id=activity.id,
                activity_kind=activity.kind,
                club_id=activity.club_id,
                title=activity.title,
                start_time=day,
                end_time=day,
                hours=credit.hours,
                checked_in_at=credit.created_at,
            )
        )
    entries.sort(key=lambda e: e.start_time, reverse=True)
    return VolunteerSummary(
        user_id=user_id, total_hours=sum(e.hours for e in entries), events=entries
    )


# ---------------------------------------------------------------- admin reports & export

EXPORT_COLUMNS = [
    "Student name",
    "Email",
    "National ID",
    "University ID",
    "Event / club activity",
    "Club",
    "Event date",
    "Checked in at (UTC)",
    "Volunteer hours",
]


def _cell(value: object) -> str:
    """A CSV cell that spreadsheet apps won't run as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def volunteer_records(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    admin_id: int,
    *,
    event_id: int | None = None,
    club_id: int | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[VolunteerRecord]:
    """One record per student per volunteering event they checked in to, oldest event
    first. Filter by one event, by a club, or neither (all clubs), optionally to events
    starting between `start` and `end` (e.g. a term). Cancelled events are left out."""
    query = select(Attendance)
    if event_id is not None:
        query = query.where(Attendance.event_id == event_id)
        event = event_gw.lookup_events([event_id]).get(event_id)
        if event is None:
            raise NotFoundError("Event not found")
        if event.volunteer_hours is None:
            raise BadRequestError(
                "This isn't a volunteering event, so it has no volunteer hours",
                reason="not_volunteer_event",
            )
    if club_id is not None:
        query = query.where(Attendance.club_id == club_id)
    attendances = list(db.scalars(query).all())
    events = event_gw.lookup_events([a.event_id for a in attendances])
    kept = []
    for a in attendances:
        event = events.get(a.event_id)
        if event is None or event.volunteer_hours is None or event.status == "cancelled":
            continue
        if start is not None and event.start_time < start:
            continue
        if end is not None and event.start_time >= end:
            continue
        kept.append((a, event))

    people = club_gw.lookup_users([a.user_id for a, _ in kept])
    club_names: dict[int, str] = {}
    records = []
    for a, event in kept:
        if event.club_id not in club_names:
            club_names[event.club_id] = club_gw.get_member_access(event.club_id, admin_id).club_name
        person = people.get(a.user_id)
        records.append(
            VolunteerRecord(
                user_id=a.user_id,
                student_name=person.full_name if person else f"Student #{a.user_id}",
                email=person.email if person else "",
                national_id=person.national_id if person else None,
                university_id=person.university_id if person else None,
                event_id=event.id,
                event_title=event.title,
                club_id=event.club_id,
                club_name=club_names[event.club_id],
                event_start=event.start_time,
                checked_in_at=a.checked_in_at,
                hours=event.volunteer_hours,
            )
        )
    if event_id is None:  # internal club / committee activities count too
        query = select(ActivityCredit, ClubActivity).join(
            ClubActivity, ClubActivity.id == ActivityCredit.activity_id
        )
        if club_id is not None:
            query = query.where(ClubActivity.club_id == club_id)
        credits = [
            (credit, activity)
            for credit, activity in db.execute(query).all()
            if (start is None or activity_start(activity) >= start)
            and (end is None or activity_start(activity) < end)
        ]
        people.update(club_gw.lookup_users(sorted({c.user_id for c, _ in credits} - set(people))))
        for credit, activity in credits:
            if activity.club_id not in club_names:
                club_names[activity.club_id] = club_gw.get_member_access(
                    activity.club_id, admin_id
                ).club_name
            person = people.get(credit.user_id)
            records.append(
                VolunteerRecord(
                    user_id=credit.user_id,
                    student_name=person.full_name if person else f"Student #{credit.user_id}",
                    email=person.email if person else "",
                    national_id=person.national_id if person else None,
                    university_id=person.university_id if person else None,
                    source="activity",
                    activity_id=activity.id,
                    event_title=activity.title
                    + (f" ({activity.committee_name})" if activity.committee_name else ""),
                    club_id=activity.club_id,
                    club_name=club_names[activity.club_id],
                    event_start=activity_start(activity),
                    checked_in_at=credit.created_at,
                    hours=credit.hours,
                )
            )
    records.sort(key=lambda r: (r.event_start, r.student_name.casefold()))
    return records


def source_key(record: VolunteerRecord) -> tuple[str, int | None]:
    """What a record comes from: ("event", id) or ("activity", id)."""
    return (record.source, record.event_id if record.source == "event" else record.activity_id)


def volunteer_report(records: list[VolunteerRecord]) -> VolunteerReport:
    """Totals and hours per student for the admin's Volunteer reports page."""
    students: dict[int, VolunteerStudentTotal] = {}
    for r in records:
        total = students.get(r.user_id)
        if total is None:
            total = students[r.user_id] = VolunteerStudentTotal(
                user_id=r.user_id,
                student_name=r.student_name,
                email=r.email,
                national_id=r.national_id,
                university_id=r.university_id,
                events=0,
                hours=0,
            )
        total.events += 1
        total.hours += r.hours
    return VolunteerReport(
        total_hours=sum(r.hours for r in records),
        record_count=len(records),
        student_count=len(students),
        event_count=len({source_key(r) for r in records}),
        missing_national_id=sum(1 for t in students.values() if not t.national_id),
        students=sorted(students.values(), key=lambda t: (-t.hours, t.student_name.casefold())),
        records=records,
    )


def export_csv(records: list[VolunteerRecord]) -> str:
    """CSV text with a UTF-8 byte order mark, so Excel shows Arabic names correctly."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(EXPORT_COLUMNS)
    for r in records:
        writer.writerow(
            [
                _cell(v)
                for v in (
                    r.student_name,
                    r.email,
                    r.national_id or "",
                    r.university_id or "",
                    r.event_title,
                    r.club_name,
                    r.event_start.date().isoformat(),
                    r.checked_in_at.strftime("%Y-%m-%d %H:%M"),
                    f"{r.hours:g}",
                )
            ]
        )
    return "\ufeff" + buffer.getvalue()


def export_xlsx(records: list[VolunteerRecord]) -> bytes:
    """An Excel workbook for filling in the national volunteering platform: a sheet with
    each student's total hours (with their National ID) and a sheet with every check-in.
    National and university IDs are stored as text so leading digits are kept."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    report = volunteer_report(records)
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="400080")  # CEMF purple

    def sheet(ws, headers: list[str], rows: list[list], text_columns: set[int], widths: list[int]):
        ws.append(headers)
        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(vertical="center")
        for row in rows:
            ws.append(row)
        for col in text_columns:
            for (cell,) in ws.iter_rows(min_row=2, min_col=col, max_col=col):
                cell.number_format = "@"
        for i, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = width
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    clubs_by_student: dict[int, list[str]] = {}
    for r in records:
        names = clubs_by_student.setdefault(r.user_id, [])
        if r.club_name not in names:
            names.append(r.club_name)

    workbook = Workbook()
    totals = workbook.active
    totals.title = "Volunteer hours"
    sheet(
        totals,
        [
            "Student name",
            "Email",
            "National ID",
            "University ID",
            "Total volunteer hours",
            "Volunteering events",
            "Clubs",
        ],
        [
            [
                s.student_name,
                s.email,
                s.national_id or "",
                s.university_id or "",
                s.hours,
                s.events,
                ", ".join(clubs_by_student.get(s.user_id, [])),
            ]
            for s in report.students
        ],
        {3, 4},
        [28, 32, 16, 16, 20, 18, 40],
    )
    details = workbook.create_sheet("Check-ins")
    sheet(
        details,
        EXPORT_COLUMNS,
        [
            [
                r.student_name,
                r.email,
                r.national_id or "",
                r.university_id or "",
                r.event_title,
                r.club_name,
                r.event_start.date().isoformat(),
                r.checked_in_at.strftime("%Y-%m-%d %H:%M"),
                r.hours,
            ]
            for r in records
        ],
        {3, 4},
        [28, 32, 16, 16, 36, 26, 14, 20, 16],
    )
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def export_filename(
    records: list[VolunteerRecord],
    *,
    event_id: int | None = None,
    club_id: int | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    term_label: str | None = None,
) -> str:
    """The download's name (no extension), e.g. "Volunteer hours - <term> - All clubs" or
    "Volunteer hours - 2026-09-01 to 2026-12-31 - Robotics Club"."""
    parts = ["Volunteer hours"]
    if event_id is not None:
        title = records[0].event_title if records else f"event {event_id}"
        parts.append(title)
    else:
        if term_label and term_label.strip():
            parts.append(term_label.strip())
        elif start or end:
            first = local_time(start).date().isoformat() if start else "start"
            # `end` is exclusive (midnight after the last day)
            last = local_time(end - timedelta(microseconds=1)).date().isoformat() if end else "now"
            parts.append(f"{first} to {last}")
        if club_id is not None:
            parts.append(records[0].club_name if records else f"club {club_id}")
        else:
            parts.append("All clubs")
    name = " - ".join(_UNSAFE.sub(" ", p).strip() for p in parts if p)
    return re.sub(r"\s+", " ", name)[:150].strip(" .") or "volunteers"


def content_disposition(filename: str) -> str:
    """`attachment` with an ASCII fallback and the UTF-8 name (Arabic term names)."""
    ascii_name = filename.encode("ascii", "ignore").decode().replace('"', "")
    ascii_name = re.sub(r"\s+", " ", ascii_name).strip(" -.") or "volunteers"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
