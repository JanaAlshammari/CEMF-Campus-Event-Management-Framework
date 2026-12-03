"""Self check-in kiosk: a shared tablet or laptop at the event entrance.

An organiser or a member of the check-in team starts a kiosk for one event on the
device. The device gets a random token (only its SHA-256 hash is stored) and is signed
out of their account, so no club or admin controls remain on it. With the token the
device can only:

* show the event and the live count,
* check in a registered attendee who types their email, university ID or National ID
  (exact match), or who finds themselves with a name search,
* end the kiosk.

Name search results show only a first name, a last initial and a masked email; IDs and
full emails are never sent to the kiosk. The token stops working when the event ends or
when the kiosk is ended (from the kiosk or from the check-in page). Volunteer hours are
credited by the check-in itself (they are calculated from attendance).
"""

import hashlib
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.attendance_service.models import Attendance, CheckInMethod, KioskSession
from services.attendance_service.schemas.attendance import (
    KioskCheckInOut,
    KioskCheckInRequest,
    KioskInfo,
    KioskMatch,
    KioskSessionOut,
    KioskStart,
    KioskStarted,
    Registrant,
)
from services.attendance_service.services.checkins import (
    _count,
    _state,
    checkin_event,
    ensure_open,
    record_check_in,
)
from services.attendance_service.models import EventCheckIn
from services.attendance_service.services.gateways import (
    ClubGateway,
    EventGateway,
    RegistrationGateway,
)
from shared.auth import CurrentUser
from shared.clients import EventInfo, UserInfo
from shared.database import utcnow
from shared.errors import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    UnauthorizedError,
)

MAX_ACTIVE_KIOSKS = 10
MAX_MATCHES = 6


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _active(query):
    now = utcnow()
    return query.where(KioskSession.ended_at.is_(None), KioskSession.expires_at > now)


def _session_out(session: KioskSession, names: dict[int, UserInfo]) -> KioskSessionOut:
    creator = names.get(session.created_by_user_id)
    return KioskSessionOut(
        id=session.id,
        event_id=session.event_id,
        label=session.label,
        created_by_user_id=session.created_by_user_id,
        created_by_name=creator.full_name if creator else None,
        created_at=session.created_at,
        expires_at=session.expires_at,
        last_used_at=session.last_used_at,
        check_in_count=session.check_in_count,
    )


# ---------------------------------------------------------------- managing kiosks


def start_kiosk(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    user: CurrentUser,
    event_id: int,
    data: KioskStart,
) -> KioskStarted:
    """Organisers or the check-in team start a kiosk for a published, upcoming event."""
    event, access = checkin_event(db, event_gw, club_gw, user, event_id)
    if event.status != "published":
        raise ConflictError("Only published events can have a kiosk", reason="not_published")
    if event.end_time <= utcnow():
        raise BadRequestError("This event has already ended", reason="event_ended")
    active = db.scalars(_active(select(KioskSession).where(KioskSession.event_id == event_id)))
    if len(active.all()) >= MAX_ACTIVE_KIOSKS:
        raise ConflictError(
            f"This event already has {MAX_ACTIVE_KIOSKS} kiosks. End one first.",
            reason="too_many_kiosks",
        )
    token = secrets.token_urlsafe(32)
    session = KioskSession(
        event_id=event_id,
        club_id=event.club_id,
        club_name=access.club_name,
        token_hash=_hash(token),
        label=data.label,
        created_by_user_id=user.id,
        expires_at=event.end_time,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    out = _session_out(session, club_gw.lookup_users([user.id]))
    return KioskStarted(**out.model_dump(), token=token)


def list_kiosks(
    db: Session, event_gw: EventGateway, club_gw: ClubGateway, user: CurrentUser, event_id: int
) -> list[KioskSessionOut]:
    """The event's active kiosks."""
    checkin_event(db, event_gw, club_gw, user, event_id)
    sessions = list(
        db.scalars(
            _active(select(KioskSession).where(KioskSession.event_id == event_id)).order_by(
                KioskSession.created_at
            )
        ).all()
    )
    names = club_gw.lookup_users([s.created_by_user_id for s in sessions])
    return [_session_out(s, names) for s in sessions]


def end_kiosk(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    user: CurrentUser,
    event_id: int,
    kiosk_id: int,
) -> None:
    """End a kiosk remotely (e.g. a tablet was left behind): its token stops working."""
    checkin_event(db, event_gw, club_gw, user, event_id)
    session = db.get(KioskSession, kiosk_id)
    if session is None or session.event_id != event_id:
        raise NotFoundError("Kiosk not found")
    if session.ended_at is None:
        session.ended_at = utcnow()
        session.ended_by_user_id = user.id
        db.commit()


# ---------------------------------------------------------------- the kiosk device


def session_from_token(db: Session, token: str | None) -> KioskSession:
    """The active kiosk for an `X-Kiosk-Token`, or 401 `kiosk_ended`."""
    session = (
        db.scalar(select(KioskSession).where(KioskSession.token_hash == _hash(token)))
        if token
        else None
    )
    if session is None or session.ended_at is not None or session.expires_at <= utcnow():
        raise UnauthorizedError(
            "This kiosk has ended. Ask a member of the check-in team to start it again.",
            reason="kiosk_ended",
        )
    session.last_used_at = utcnow()
    db.commit()
    return session


def _event(event_gw: EventGateway, session: KioskSession) -> EventInfo:
    event = event_gw.lookup_events([session.event_id]).get(session.event_id)
    if event is None:
        raise UnauthorizedError("This kiosk's event no longer exists", reason="kiosk_ended")
    return event


def kiosk_info(
    db: Session, event_gw: EventGateway, registration_gw: RegistrationGateway, session: KioskSession
) -> KioskInfo:
    """The event and live counts for the kiosk screen."""
    event = _event(event_gw, session)
    state = _state(event, db.get(EventCheckIn, event.id))
    return KioskInfo(
        event_id=event.id,
        title=event.title,
        club_name=session.club_name,
        location=event.location,
        start_time=event.start_time,
        end_time=event.end_time,
        volunteer_hours=event.volunteer_hours,
        is_open=state.is_open and event.status == "published",
        opens_at=state.opens_at,
        checked_in=_count(db, event.id),
        registered=len(registration_gw.registrants(event.id)),
        label=session.label,
    )


def end_own_kiosk(db: Session, session: KioskSession) -> None:
    """The kiosk device ends itself."""
    session.ended_at = utcnow()
    db.commit()


def _names(full_name: str) -> tuple[str, str]:
    """("Noura", "Noura A.") from "Noura Alshammari"."""
    parts = full_name.split()
    if not parts:
        return "there", "Attendee"
    display = parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0]}."
    return parts[0], display


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}•••@{domain}" if domain else "•••"


def search(
    db: Session,
    club_gw: ClubGateway,
    registration_gw: RegistrationGateway,
    session: KioskSession,
    name: str,
) -> list[KioskMatch]:
    """Registered attendees whose name matches every word typed (word starts, any case)."""
    registrants = registration_gw.registrants(session.event_id)
    people = club_gw.lookup_users([r.user_id for r in registrants])
    words = name.casefold().split()
    matches = []
    for r in registrants:
        person = people.get(r.user_id)
        if person is None:
            continue
        parts = person.full_name.casefold().split()
        if all(any(p.startswith(w) for p in parts) for w in words):
            matches.append(
                KioskMatch(
                    registration_id=r.registration_id,
                    display_name=_names(person.full_name)[1],
                    email_hint=_mask_email(person.email),
                    checked_in=r.checked_in_at is not None,
                )
            )
    return sorted(matches, key=lambda m: m.display_name.casefold())[:MAX_MATCHES]


def _find(
    registrants: list[Registrant], people: dict[int, UserInfo], data: KioskCheckInRequest
) -> Registrant:
    if data.registration_id is not None:
        found = next((r for r in registrants if r.registration_id == data.registration_id), None)
    else:
        ident = (data.identifier or "").strip()
        lowered = ident.lower()

        def matches(person: UserInfo | None) -> bool:
            return person is not None and (
                person.email.lower() == lowered
                or (person.university_id is not None and person.university_id == ident)
                or (person.national_id is not None and person.national_id == ident)
            )

        found = next((r for r in registrants if matches(people.get(r.user_id))), None)
    if found is None:
        raise NotFoundError(
            "We couldn't find a registration for this event. Check what you typed, or ask "
            "the check-in team for help.",
            reason="not_registered",
        )
    return found


def kiosk_check_in(
    db: Session,
    event_gw: EventGateway,
    club_gw: ClubGateway,
    registration_gw: RegistrationGateway,
    session: KioskSession,
    data: KioskCheckInRequest,
) -> tuple[KioskCheckInOut, int | None]:
    """Check in a registered attendee at the kiosk. Returns the welcome screen and, if a
    certificate is due, the certificate to render in the background."""
    event = _event(event_gw, session)
    ensure_open(db, event)
    registrants = registration_gw.registrants(event.id)
    people = club_gw.lookup_users([r.user_id for r in registrants])
    registrant = _find(registrants, people, data)
    person = people.get(registrant.user_id)
    first, display = _names(person.full_name if person else "")

    existing = db.scalar(
        select(Attendance).where(Attendance.registration_id == registrant.registration_id)
    )
    certificate_id = None
    if existing is None:
        try:
            out, certificate_id = record_check_in(
                db,
                event,
                session.club_name,
                club_gw,
                registration_gw,
                registrant.ticket_code,
                CheckInMethod.KIOSK,
                session.created_by_user_id,
            )
        except ConflictError as exc:
            if exc.reason != "already_checked_in":
                raise
            existing = db.scalar(
                select(Attendance).where(Attendance.registration_id == registrant.registration_id)
            )
        else:
            session.check_in_count += 1
            db.commit()
            return (
                KioskCheckInOut(
                    status="checked_in",
                    first_name=first,
                    display_name=display,
                    checked_in_at=out.checked_in_at,
                    late=out.late,
                    volunteer_hours=event.volunteer_hours,
                    certificate=out.certificate_status is not None,
                    checked_in_count=out.checked_in_count,
                ),
                certificate_id,
            )
    return (
        KioskCheckInOut(
            status="already_checked_in",
            first_name=first,
            display_name=display,
            checked_in_at=existing.checked_in_at if existing else utcnow(),
            late=False,
            volunteer_hours=event.volunteer_hours,
            certificate=bool(existing and existing.certificate),
            checked_in_count=_count(db, event.id),
        ),
        None,
    )
