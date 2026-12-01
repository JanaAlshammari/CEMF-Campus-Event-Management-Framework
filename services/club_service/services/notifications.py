"""In-app notifications: who gets them, and reading / marking them as read.

Notifications are created in the same transaction as the action that causes them
(an application decision, a new announcement), so they exist exactly when the
action does. Events live in the Event service, which reports a published event
through an internal endpoint.

Who is notified about a club:
- accepted members of the club, for every announcement and every published event;
- students who favorited the club, for public announcements and published events
  (members-only announcements go to members only);
- the organiser who requested a venue or equipment, and the club's president and vice
  president, when an admin approves or rejects the request.
The person who caused the notification never gets it.
"""

from collections.abc import Iterable

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from services.club_service.models import (
    Club,
    ClubFavorite,
    Membership,
    MembershipStatus,
    Notification,
    NotificationKind,
    User,
)
from services.club_service.schemas.announcements import (
    BookingDecisionNotice,
    EventPublishedNotice,
    NotificationOut,
)
from shared.auth import PRESIDENT_ROLES
from shared.database import utcnow
from shared.errors import NotFoundError

BODY_PREVIEW = 200


def preview(text: str, limit: int = BODY_PREVIEW) -> str:
    """The first `limit` characters of `text` on one line, with an ellipsis if cut."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def club_audience(
    db: Session, club_id: int, *, include_favorites: bool, exclude_user_id: int | None = None
) -> set[int]:
    """Ids of active users to notify about a club."""
    members = select(Membership.user_id).where(
        Membership.club_id == club_id, Membership.status == MembershipStatus.ACCEPTED
    )
    ids = set(
        db.scalars(select(User.id).where(User.id.in_(members), User.is_active.is_(True))).all()
    )
    if include_favorites:
        fans = select(ClubFavorite.user_id).where(ClubFavorite.club_id == club_id)
        ids |= set(
            db.scalars(select(User.id).where(User.id.in_(fans), User.is_active.is_(True))).all()
        )
    ids.discard(exclude_user_id)
    return ids


def notify_booking_decision(db: Session, club_id: int, data: BookingDecisionNotice) -> int:
    """Tell the requester and the club's president / vice president about a decision."""
    club = db.get(Club, club_id)
    if club is None:
        raise NotFoundError("Club not found")
    leaders = select(Membership.user_id).where(
        Membership.club_id == club_id,
        Membership.status == MembershipStatus.ACCEPTED,
        Membership.club_role.in_(PRESIDENT_ROLES),
    )
    ids = set(
        db.scalars(
            select(User.id).where(
                (User.id == data.booked_by_user_id) | User.id.in_(leaders),
                User.is_active.is_(True),
            )
        ).all()
    )
    verb = "approved" if data.approved else "rejected"
    body = f"{club.name}'s request for {data.resource_name} was {verb}."
    if data.note:
        body += f" Note from the administrator: {data.note}"
    count = add_notifications(
        db,
        ids,
        NotificationKind.BOOKING_APPROVED if data.approved else NotificationKind.BOOKING_REJECTED,
        f"Booking {verb}: {data.resource_name}",
        body,
        f"/pages/resources.html?club={club_id}#requests",
        club_id,
    )
    db.commit()
    return count


def add_notifications(
    db: Session,
    user_ids: Iterable[int],
    kind: NotificationKind,
    title: str,
    body: str = "",
    link: str = "",
    club_id: int | None = None,
) -> int:
    """Queue one notification per user in the current transaction (the caller commits)."""
    rows = [
        Notification(
            user_id=user_id,
            kind=kind,
            title=preview(title, 255),
            body=preview(body, 500),
            link=link,
            club_id=club_id,
        )
        for user_id in sorted(set(user_ids))
    ]
    db.add_all(rows)
    return len(rows)


def notify_event_published(db: Session, club_id: int, notice: EventPublishedNotice) -> int:
    """Tell the club's members and fans that it opened a new event."""
    club = db.get(Club, club_id)
    if club is None:
        raise NotFoundError("Club not found")
    if not club.is_active:
        return 0
    recipients = club_audience(
        db, club_id, include_favorites=True, exclude_user_id=notice.published_by_user_id
    )
    body = f"Registration is open. {notice.location}".strip()
    count = add_notifications(
        db,
        recipients,
        NotificationKind.EVENT_PUBLISHED,
        f"New event from {club.name}: {notice.title}",
        body,
        f"/pages/event.html?id={notice.event_id}",
        club_id,
    )
    db.commit()
    return count


# ---------------------------------------------------------------- the user's notifications


def to_out(n: Notification) -> NotificationOut:
    """Response schema for a notification."""
    return NotificationOut(
        id=n.id,
        kind=n.kind,
        title=n.title,
        body=n.body,
        link=n.link,
        club_id=n.club_id,
        created_at=n.created_at,
        read_at=n.read_at,
    )


def unread_count(db: Session, user: User) -> int:
    """How many unread notifications the user has."""
    return (
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        )
        or 0
    )


def list_notifications(
    db: Session, user: User, unread_only: bool, limit: int, offset: int
) -> tuple[list[Notification], int]:
    """The user's notifications, newest first."""
    query = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return list(items), total


def mark_read(db: Session, user: User, notification_id: int) -> Notification:
    """Mark one of the user's notifications as read (repeating is harmless)."""
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise NotFoundError("Notification not found")
    if n.read_at is None:
        n.read_at = utcnow()
        db.commit()
        db.refresh(n)
    return n


def mark_all_read(db: Session, user: User) -> int:
    """Mark every unread notification of the user as read. Returns how many changed."""
    result = db.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    db.commit()
    return result.rowcount or 0
