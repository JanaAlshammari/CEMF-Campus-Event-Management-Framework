"""The event's check-in team: club members who may run its check-in tool.

Organisers (president, vice president, committee leaders, admins) can already check
attendees in. They can also assign other accepted members of the club, such as the
organising / events committee or volunteers for the day, so several people can scan
tickets from their own phones at the same time. Team members can open and close
check-in, scan or type tickets, see the live count and start a self check-in kiosk;
they cannot manage the team or issue certificates.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.attendance_service.models import CheckInStaff, EventCheckIn
from services.attendance_service.schemas.attendance import AssignmentOut, StaffOut
from services.attendance_service.services.checkins import (
    _state,
    checkin_event,
    organiser_event,
)
from services.attendance_service.services.gateways import ClubGateway, EventGateway
from shared.auth import CurrentUser
from shared.clients import EventInfo
from shared.database import utcnow
from shared.errors import BadRequestError, ConflictError, NotFoundError


def _staff_out(rows: list[CheckInStaff], club_gw: ClubGateway) -> list[StaffOut]:
    people = club_gw.lookup_users([r.user_id for r in rows])
    out = [
        StaffOut(
            user_id=r.user_id,
            full_name=people[r.user_id].full_name if r.user_id in people else None,
            added_at=r.created_at,
        )
        for r in rows
    ]
    return sorted(out, key=lambda s: (s.full_name or "").lower())


def _rows(db: Session, event_id: int) -> list[CheckInStaff]:
    return list(db.scalars(select(CheckInStaff).where(CheckInStaff.event_id == event_id)).all())


def list_staff(
    db: Session, event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, event_id: int
) -> list[StaffOut]:
    """The check-in team (visible to organisers and the team itself)."""
    checkin_event(db, event_gw, club_gw, user, event_id)
    return _staff_out(_rows(db, event_id), club_gw)


def _ensure_upcoming(event: EventInfo) -> None:
    if event.status == "cancelled":
        raise ConflictError("This event has been cancelled", reason="event_cancelled")
    if event.end_time <= utcnow():
        raise BadRequestError("This event has already ended", reason="event_ended")


def add_staff(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    user: CurrentUser,
    event_id: int,
    user_ids: list[int],
) -> list[StaffOut]:
    """Organisers add accepted club members to the team (already added ones are skipped).
    Anyone who isn't an active, accepted member of the club -> `400 not_club_member`."""
    event, _ = organiser_event(event_gw, club_gw, user, event_id)
    _ensure_upcoming(event)
    existing = {r.user_id for r in _rows(db, event_id)}
    new_ids = [uid for uid in dict.fromkeys(user_ids) if uid not in existing]
    people = club_gw.lookup_users(new_ids)
    for uid in new_ids:
        person = people.get(uid)
        if person is None or not person.is_active:
            raise BadRequestError(
                f"User {uid} doesn't exist or is deactivated", reason="not_club_member"
            )
        member = club_gw.get_member_access(event.club_id, uid)
        if member.membership_status != "accepted":
            raise BadRequestError(
                f"{person.full_name} isn't a member of this club. Only club members can join "
                "the check-in team.",
                reason="not_club_member",
            )
    for uid in new_ids:
        db.add(
            CheckInStaff(
                event_id=event_id, club_id=event.club_id, user_id=uid, added_by_user_id=user.id
            )
        )
    db.commit()
    return _staff_out(_rows(db, event_id), club_gw)


def remove_staff(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    user: CurrentUser,
    event_id: int,
    user_id: int,
) -> None:
    """Organisers remove someone from the team."""
    organiser_event(event_gw, club_gw, user, event_id)
    row = db.scalar(
        select(CheckInStaff).where(
            CheckInStaff.event_id == event_id, CheckInStaff.user_id == user_id
        )
    )
    if row is None:
        raise NotFoundError("This person isn't on the check-in team")
    db.delete(row)
    db.commit()


def my_assignments(db: Session, event_gw: EventGateway, user: CurrentUser) -> list[AssignmentOut]:
    """Upcoming or running events where the caller is on the check-in team, soonest first."""
    rows = list(db.scalars(select(CheckInStaff).where(CheckInStaff.user_id == user.id)).all())
    events = event_gw.lookup_events([r.event_id for r in rows])
    now = utcnow()
    out = []
    for r in rows:
        event = events.get(r.event_id)
        if event is None or event.status != "published" or event.end_time <= now:
            continue
        out.append(
            AssignmentOut(
                event_id=event.id,
                club_id=event.club_id,
                title=event.title,
                start_time=event.start_time,
                end_time=event.end_time,
                location=event.location,
                is_open=_state(event, db.get(EventCheckIn, event.id)).is_open,
            )
        )
    return sorted(out, key=lambda a: a.start_time)
