"""Volunteer hours: students see their own; admins anyone's."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response
from sqlalchemy.orm import Session

from services.attendance_service.database import get_db
from services.attendance_service.schemas.attendance import (
    TermCertificateAdminOut,
    TermIssue,
    TermIssueResult,
    TermOut,
    VolunteerRecord,
    VolunteerReport,
    VolunteerSummary,
    term_label_for,
)
from services.attendance_service.services import term_certificates as term_service
from services.attendance_service.services import volunteering
from services.attendance_service.services.gateways import (
    ClubGateway,
    EventGateway,
    get_club_gateway,
    get_event_gateway,
)
from shared.auth import CurrentUser, get_current_user
from shared.errors import BadRequestError, ForbiddenError

router = APIRouter(prefix="/volunteering", tags=["volunteering"])


@router.get("/me", response_model=VolunteerSummary)
def my_volunteer_hours(
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    db: Session = Depends(get_db),
) -> VolunteerSummary:
    """Your volunteer hours: every volunteering event you checked in to, and the total."""
    return volunteering.volunteer_summary(db, event_gw, user.id)


@router.get("/users/{user_id}", response_model=VolunteerSummary)
def user_volunteer_hours(
    user_id: int,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    db: Session = Depends(get_db),
) -> VolunteerSummary:
    """**Admin** (or the student themselves): a student's volunteer hours."""
    if not user.is_admin and user.id != user_id:
        raise ForbiddenError("Only admins can see other students' volunteer hours")
    return volunteering.volunteer_summary(db, event_gw, user_id)


def _admin_records(
    user: CurrentUser,
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    event_id: int | None,
    club_id: int | None,
    start_time: datetime | None,
    end_time: datetime | None,
) -> list[VolunteerRecord]:
    if not user.is_admin:
        raise ForbiddenError("Only administrators can see volunteer records")
    if event_id is not None and club_id is not None:
        raise BadRequestError("Give event_id or club_id, not both")
    if any(t is not None and t.tzinfo is None for t in (start_time, end_time)):
        raise BadRequestError("Times must include a timezone, e.g. 2026-09-01T00:00:00Z")
    if start_time and end_time and end_time <= start_time:
        raise BadRequestError("end_time must be after start_time")
    return volunteering.volunteer_records(
        db,
        event_gw,
        club_gw,
        user.id,
        event_id=event_id,
        club_id=club_id,
        start=start_time,
        end=end_time,
    )


@router.get("/report", response_model=VolunteerReport)
def volunteer_report(
    event_id: int | None = Query(default=None, description="One volunteering event"),
    club_id: int | None = Query(default=None, description="One club (omit for all clubs)"),
    start_time: datetime | None = Query(default=None, description="Events starting from"),
    end_time: datetime | None = Query(default=None, description="Events starting before"),
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> VolunteerReport:
    """**Admin:** volunteer hours for an event, a club or all clubs, optionally limited to
    events starting in a date range (a term): totals, hours per student (most first) and
    every record. Same data as the CSV export, including National IDs."""
    records = _admin_records(user, db, event_gw, club_gw, event_id, club_id, start_time, end_time)
    return volunteering.volunteer_report(records)


@router.get("/export", response_class=Response)
def export_volunteers(
    event_id: int | None = Query(default=None, description="One volunteering event"),
    club_id: int | None = Query(default=None, description="One club (omit for all clubs)"),
    start_time: datetime | None = Query(default=None, description="Events starting from"),
    end_time: datetime | None = Query(default=None, description="Events starting before"),
    file_format: Literal["csv", "xlsx"] = Query(
        default="csv", alias="format", description="`csv`, or `xlsx` (Excel workbook)"
    ),
    semester: Literal["first", "second"] | None = Query(
        default=None, description="Term for the file name: first (الأول) or second (الثاني)"
    ),
    academic_year: str | None = Query(
        default=None, max_length=20, description='With `semester`: e.g. "2026-2027" or "26-27"'
    ),
    term_label: str | None = Query(
        default=None, max_length=120, description="Or a ready term name for the file name"
    ),
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> Response:
    """**Admin:** CSV (or `format=xlsx`: an Excel workbook with each student's total hours
    and every check-in) of checked-in volunteers (name, email, 10-digit National ID,
    university ID, event, club, date, credited hours) for submitting volunteer hours to
    the national volunteering platform. Give `event_id`, `club_id`, or neither for all
    clubs, with an optional date range. Club officers never see National IDs. The file is
    named after the term (`semester` + `academic_year`, built like the certificates' term
    name), or else the dates, and the club."""
    if (semester is None) != (academic_year is None):
        raise BadRequestError("Give both semester and academic_year, or neither")
    if semester is not None and academic_year is not None:
        try:
            term_label = term_label_for(semester, academic_year)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc
    records = _admin_records(user, db, event_gw, club_gw, event_id, club_id, start_time, end_time)
    name = volunteering.export_filename(
        records,
        event_id=event_id,
        club_id=club_id,
        start=start_time,
        end=end_time,
        term_label=term_label,
    )
    if file_format == "xlsx":
        return Response(
            content=volunteering.export_xlsx(records),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": volunteering.content_disposition(f"{name}.xlsx")},
        )
    return Response(
        content=volunteering.export_csv(records).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": volunteering.content_disposition(f"{name}.csv")},
    )


@router.post("/term-certificates", response_model=TermIssueResult)
def issue_term_certificates(
    data: TermIssue,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(get_current_user),
    event_gw: EventGateway = Depends(get_event_gateway),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> TermIssueResult:
    """**Admin:** issue end-of-term volunteering certificates for a term that has ended
    (`400 term_not_ended` otherwise): one per student and college, with the term label,
    the clubs and the total hours of the volunteering events that started in the term.
    Running it again for the same term updates the hours and PDFs (same certificate IDs).
    PDFs are rendered in the background."""
    if not user.is_admin:
        raise ForbiddenError("Only administrators can issue end-of-term certificates")
    result, ids = term_service.issue_term_certificates(db, event_gw, club_gw, user, data)
    for certificate_id in ids:
        background_tasks.add_task(term_service.generate_term_certificate, certificate_id)
    return result


@router.get("/terms", response_model=list[TermOut])
def list_terms(
    user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[TermOut]:
    """**Admin:** the terms end-of-term certificates were prepared for (name, first day,
    `end_time` = the day after the last day, certificate counts), newest first. Volunteer
    reports use it to pick a term instead of typing its dates."""
    if not user.is_admin:
        raise ForbiddenError("Only administrators can see terms")
    return term_service.list_terms(db)


@router.get("/term-certificates", response_model=list[TermCertificateAdminOut])
def list_term_certificates(
    start_time: datetime | None = Query(default=None, description="The term's start"),
    end_time: datetime | None = Query(default=None, description="The term's end"),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TermCertificateAdminOut]:
    """**Admin:** issued end-of-term certificates (one term, or all), most hours first."""
    if not user.is_admin:
        raise ForbiddenError("Only administrators can see issued certificates")
    return term_service.list_term_certificates(db, start_time, end_time)
