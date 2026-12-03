"""Check-in rules: opening/closing check-in, single check-in per ticket, live counts.

A check-in is accepted only when:
  * the caller organises the event's club (or is an admin), or is on the event's
    check-in team (club members the organisers assigned, e.g. the events committee),
    or it comes from one of the event's self check-in kiosks,
  * the event is published and check-in has been opened and the event hasn't ended,
  * the Registration service confirms the ticket exists, belongs to this event, is
    not cancelled and has not been used. It marks the ticket used in one atomic
    UPDATE, so simultaneous scans of the same ticket can't both succeed.
Rejections carry a machine-readable `reason`: not_found, wrong_event, cancelled,
already_checked_in, check_in_closed, event_cancelled.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from services.attendance_service.models import (
    Attendance,
    Certificate,
    CertificateStatus,
    CheckInMethod,
    CheckInStaff,
    EventCheckIn,
)
from services.attendance_service.schemas.attendance import (
    AttendanceOut,
    CheckInAccessOut,
    CheckInOut,
    CheckInStateOut,
    CheckInSummary,
)
from services.attendance_service.services.certificates import new_certificate_uid
from services.attendance_service.services.gateways import (
    ClubGateway,
    EventGateway,
    RegistrationGateway,
)
from shared.auth import CurrentUser
from shared.clients import EventInfo
from shared.config import get_settings
from shared.database import utcnow
from shared.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from shared.schemas import ClubAccessInfo


def organiser_event(
    event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, event_id: int
) -> tuple[EventInfo, ClubAccessInfo]:
    """Load the event and make sure the caller may run its check-in."""
    event = event_gw.get_event(event_id, user.token)
    access = club_gw.get_access(event.club_id, user.token)
    if not access.can_manage_events:
        raise ForbiddenError("Only the club's organisers can run check-in for this event")
    return event, access


def is_staff(db: Session, event_id: int, user_id: int) -> bool:
    """Whether the user is on the event's check-in team."""
    return (
        db.scalar(
            select(CheckInStaff.id).where(
                CheckInStaff.event_id == event_id, CheckInStaff.user_id == user_id
            )
        )
        is not None
    )


def check_in_access(
    db: Session, event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, event_id: int
) -> tuple[EventInfo, ClubAccessInfo, CheckInAccessOut]:
    """The event, the caller's club access and what they may do with check-in."""
    event = event_gw.get_event(event_id, user.token)
    access = club_gw.get_access(event.club_id, user.token)
    staff = is_staff(db, event_id, user.id)
    return (
        event,
        access,
        CheckInAccessOut(
            event_id=event_id,
            can_check_in=access.can_manage_events or staff,
            is_organiser=access.can_manage_events,
            is_staff=staff,
        ),
    )


def checkin_event(
    db: Session, event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, event_id: int
) -> tuple[EventInfo, ClubAccessInfo]:
    """Load the event and make sure the caller may use its check-in tool (organisers and
    the event's check-in team)."""
    event, access, rights = check_in_access(db, event_gw, club_gw, user, event_id)
    if not rights.can_check_in:
        raise ForbiddenError(
            "Only the club's organisers and the event's check-in team can run its check-in"
        )
    return event, access


def _window(event: EventInfo) -> tuple[datetime, datetime]:
    """(earliest time check-in can be opened, time check-in stops)."""
    opens = event.start_time - timedelta(minutes=get_settings().checkin_opens_minutes_before)
    return opens, event.end_time


def _state(event: EventInfo, row: EventCheckIn | None) -> CheckInStateOut:
    """Current check-in state; it closes automatically when the event ends."""
    opens, closes = _window(event)
    return CheckInStateOut(
        event_id=event.id,
        is_open=bool(row and row.is_open and utcnow() < closes),
        opened_at=row.opened_at if row else None,
        closed_at=row.closed_at if row else None,
        opens_at=opens,
        closes_at=closes,
    )


def qualifies_for_certificate(event: EventInfo, checked_in_at: datetime) -> bool:
    """Attendance threshold: checked in no later than N minutes after the start."""
    limit = event.start_time + timedelta(minutes=get_settings().certificate_max_late_minutes)
    return checked_in_at <= limit


# ---------------------------------------------------------------- open / close


def get_state(
    db: Session, event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, event_id: int
) -> CheckInStateOut:
    """Organisers and the check-in team: is check-in open?"""
    event, _ = checkin_event(db, event_gw, club_gw, user, event_id)
    return _state(event, db.get(EventCheckIn, event_id))


def open_check_in(
    db: Session, event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, event_id: int
) -> CheckInStateOut:
    """Organisers or the check-in team open check-in (from N minutes before the start
    until the event ends)."""
    event, _ = checkin_event(db, event_gw, club_gw, user, event_id)
    if event.status != "published":
        raise ConflictError("Only published events can open check-in", reason="not_published")
    opens, closes = _window(event)
    now = utcnow()
    if now < opens:
        raise BadRequestError(
            f"Check-in can be opened from {opens.isoformat()} "
            f"({get_settings().checkin_opens_minutes_before} minutes before the start)",
            reason="too_early",
        )
    if now >= closes:
        raise BadRequestError("This event has already ended", reason="event_ended")

    row = db.get(EventCheckIn, event_id) or EventCheckIn(event_id=event_id, club_id=event.club_id)
    row.is_open = True
    row.opened_at = now
    row.closed_at = None
    row.opened_by_user_id = user.id
    db.add(row)
    db.commit()
    return _state(event, row)


def close_check_in(
    db: Session, event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, event_id: int
) -> CheckInStateOut:
    """Organisers or the check-in team close check-in; it can be opened again while the
    event is running."""
    event, _ = checkin_event(db, event_gw, club_gw, user, event_id)
    row = db.get(EventCheckIn, event_id)
    if row is None or not row.is_open:
        raise ConflictError("Check-in is not open for this event", reason="check_in_closed")
    row.is_open = False
    row.closed_at = utcnow()
    db.commit()
    return _state(event, row)


# ---------------------------------------------------------------- check-in


def check_in(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    registration_gw: RegistrationGateway,
    user: CurrentUser,
    event_id: int,
    ticket_code: str,
    method: CheckInMethod,
) -> tuple[CheckInOut, int | None]:
    """Check a ticket in. Returns the scanner response and, if a certificate is due,
    the id of the certificate to render in the background."""
    event, access = checkin_event(db, event_gw, club_gw, user, event_id)
    return record_check_in(
        db, event, access.club_name, club_gw, registration_gw, ticket_code, method, user.id
    )


def ensure_open(db: Session, event: EventInfo) -> None:
    """409 unless the event can take check-ins right now."""
    if event.status == "cancelled":
        raise ConflictError("This event has been cancelled", reason="event_cancelled")
    if not _state(event, db.get(EventCheckIn, event.id)).is_open:
        raise ConflictError("Check-in is not open for this event", reason="check_in_closed")


def record_check_in(
    db: Session,
    event: EventInfo,
    club_name: str,
    club_gw: ClubGateway,
    registration_gw: RegistrationGateway,
    ticket_code: str,
    method: CheckInMethod,
    actor_id: int,
) -> tuple[CheckInOut, int | None]:
    """Validate the ticket with the Registration service and record the attendance (and
    a certificate if the student is on time). Shared by the scanner and the kiosk;
    `actor_id` is who checked them in (for a kiosk, whoever started it)."""
    event_id = event.id
    ensure_open(db, event)
    result = registration_gw.check_in(ticket_code, event_id)
    if result.result == "not_found":
        raise NotFoundError(result.message, reason="not_found")
    if result.result in ("wrong_event", "cancelled"):
        raise ConflictError(result.message, reason=result.result)
    if result.result not in ("accepted", "already_checked_in"):
        raise ConflictError(result.message, reason=result.result)

    existing = db.scalar(
        select(Attendance).where(Attendance.registration_id == result.registration_id)
    )
    if existing is not None:
        when = existing.checked_in_at.strftime("%H:%M UTC")
        raise ConflictError(
            f"This ticket has already been used (checked in at {when})",
            reason="already_checked_in",
        )
    # Either a fresh check-in, or the ticket was marked used but our record is
    # missing (e.g. a crash between the two steps): record it now.
    person = club_gw.lookup_users([result.user_id]).get(result.user_id)
    checked_in_at = result.checked_in_at or utcnow()
    attendance = Attendance(
        event_id=event_id,
        club_id=event.club_id,
        registration_id=result.registration_id,
        user_id=result.user_id,
        ticket_code=result.ticket_code,
        method=method,
        checked_in_at=checked_in_at,
        checked_in_by_user_id=actor_id,
    )
    db.add(attendance)

    certificate: Certificate | None = None
    late = not qualifies_for_certificate(event, checked_in_at)
    if not late:
        certificate = Certificate(
            certificate_uid=new_certificate_uid(),
            event_id=event_id,
            user_id=result.user_id,
            status=CertificateStatus.PENDING,
            student_name=person.full_name if person else f"Student #{result.user_id}",
            event_title=event.title,
            club_name=club_name,
            event_start=event.start_time,
            event_end=event.end_time,
        )
        attendance.certificate = certificate
    try:
        db.commit()
    except IntegrityError as exc:  # a parallel request recorded the same attendance
        db.rollback()
        raise ConflictError(
            "This ticket has already been used", reason="already_checked_in"
        ) from exc

    response = CheckInOut(
        attendance_id=attendance.id,
        user_id=attendance.user_id,
        student_name=person.full_name if person else None,
        university_id=person.university_id if person else None,
        ticket_code=attendance.ticket_code,
        method=attendance.method,
        checked_in_at=attendance.checked_in_at,
        late=late,
        certificate_status=certificate.status if certificate else None,
        checked_in_count=_count(db, event_id),
    )
    return response, certificate.id if certificate else None


# ---------------------------------------------------------------- reports


def _count(db: Session, event_id: int) -> int:
    """Number of check-ins for an event."""
    return (
        db.scalar(
            select(func.count()).select_from(Attendance).where(Attendance.event_id == event_id)
        )
        or 0
    )


def summary(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    registration_gw: RegistrationGateway,
    user: CurrentUser,
    event_id: int,
) -> CheckInSummary:
    """Live counters for the scanner screen (organisers and the check-in team)."""
    event, _ = checkin_event(db, event_gw, club_gw, user, event_id)
    state = _state(event, db.get(EventCheckIn, event_id))
    by_method = dict(
        db.execute(
            select(Attendance.method, func.count())
            .where(Attendance.event_id == event_id)
            .group_by(Attendance.method)
        ).all()
    )
    last = db.scalar(
        select(func.max(Attendance.checked_in_at)).where(Attendance.event_id == event_id)
    )
    return CheckInSummary(
        **state.model_dump(),
        checked_in=sum(by_method.values()),
        registered=registration_gw.registered_count(event_id, user.token),
        qr_count=by_method.get(CheckInMethod.QR, 0),
        manual_count=by_method.get(CheckInMethod.MANUAL, 0),
        kiosk_count=by_method.get(CheckInMethod.KIOSK, 0),
        last_check_in_at=last,
    )


def list_attendance(
    db: Session, event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, event_id: int
) -> list[AttendanceOut]:
    """Organisers and the check-in team: everyone checked in, newest first, with names."""
    checkin_event(db, event_gw, club_gw, user, event_id)
    rows = db.scalars(
        select(Attendance)
        .options(joinedload(Attendance.certificate))
        .where(Attendance.event_id == event_id)
        .order_by(Attendance.checked_in_at.desc())
    ).all()
    people = club_gw.lookup_users([r.user_id for r in rows])
    return [
        AttendanceOut(
            id=r.id,
            user_id=r.user_id,
            student_name=people[r.user_id].full_name if r.user_id in people else None,
            university_id=people[r.user_id].university_id if r.user_id in people else None,
            ticket_code=r.ticket_code,
            method=r.method,
            checked_in_at=r.checked_in_at,
            certificate_status=r.certificate.status if r.certificate else None,
        )
        for r in rows
    ]
