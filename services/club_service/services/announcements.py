"""Official club announcements and the campus-wide feed.

Two kinds of club content are kept apart:
- **Member posts** (``ClubPost``, Step 3): written by members as themselves.
- **Announcements** (this module): posted *as the club* by its president, committee
  leaders or an admin. Each has an audience:
  - ``public``: every logged-in student sees it on the club page and in the campus
    feed (filterable by the club's college). Workshops, events, open volunteer calls.
  - ``members``: only the club's accepted members (and admins) see it.

Posting one notifies the club's members, plus the students who favorited the club
when it is public. Club chat groups are a separate, later feature.
"""

from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.orm import Session

from services.club_service.models import (
    AnnouncementAudience,
    AnnouncementKind,
    Club,
    ClubAnnouncement,
    ClubFavorite,
    GlobalRole,
    Membership,
    MembershipStatus,
    NotificationKind,
    User,
)
from services.club_service.schemas.announcements import (
    AnnouncementAuthor,
    AnnouncementCreate,
    AnnouncementOut,
    AnnouncementUpdate,
    FeedClub,
)
from services.club_service.services.access import (
    ClubPermission,
    require_club_permission,
    resolve_club_access,
)
from services.club_service.services.clubs import get_visible_club
from services.club_service.services.notifications import (
    add_notifications,
    club_audience,
    preview,
)
from services.club_service.services.profiles import logo_url
from shared.auth import ORGANISER_ROLES as SHARED_ORGANISER_ROLES
from shared.database import utcnow
from shared.errors import ConflictError, NotFoundError

ORGANISER_ROLES = tuple(SHARED_ORGANISER_ROLES)


def _organised_club_ids(db: Session, user: User) -> set[int]:
    """Clubs where the user is president, vice president or a committee leader."""
    return set(
        db.scalars(
            select(Membership.club_id).where(
                Membership.user_id == user.id,
                Membership.status == MembershipStatus.ACCEPTED,
                Membership.club_role.in_(ORGANISER_ROLES),
            )
        ).all()
    )


def _member_club_ids(db: Session, user: User) -> set[int]:
    """Clubs where the user is an accepted member (any role)."""
    return set(
        db.scalars(
            select(Membership.club_id).where(
                Membership.user_id == user.id, Membership.status == MembershipStatus.ACCEPTED
            )
        ).all()
    )


def to_announcement_out(
    db: Session, items: list[ClubAnnouncement], viewer: User
) -> list[AnnouncementOut]:
    """Response schemas, with whether the viewer may edit or delete each one."""
    if not items:
        return []
    is_admin = viewer.role == GlobalRole.ADMIN
    organised = set() if is_admin else _organised_club_ids(db, viewer)
    out = []
    for a in items:
        club = a.club
        out.append(
            AnnouncementOut(
                id=a.id,
                club_id=a.club_id,
                club_name=club.name,
                club_logo_url=logo_url(club),
                college_short_name=club.college_ref.short_name if club.college_ref else "",
                audience=a.audience,
                kind=a.kind,
                title=a.title,
                body=a.body,
                event_id=a.event_id,
                author=(
                    AnnouncementAuthor(id=a.author.id, full_name=a.author.full_name)
                    if a.author
                    else None
                ),
                created_at=a.created_at,
                edited_at=a.edited_at,
                can_manage=is_admin or a.club_id in organised,
            )
        )
    return out


def _page(db: Session, query, limit: int, offset: int) -> tuple[list[ClubAnnouncement], int]:
    """Count and fetch one page, newest first."""
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(ClubAnnouncement.created_at.desc(), ClubAnnouncement.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return list(items), total


# ---------------------------------------------------------------- reading


def list_club_announcements(
    db: Session,
    club_id: int,
    viewer: User,
    limit: int,
    offset: int,
    audience: AnnouncementAudience | None = None,
) -> tuple[list[AnnouncementOut], int, bool]:
    """A club's announcements, newest first (optionally only one audience).

    Everyone sees public ones; members and admins also see members-only ones. The
    third value says whether the viewer sees members-only announcements.
    """
    get_visible_club(db, club_id, viewer)
    access = resolve_club_access(db, viewer, club_id)
    sees_members = access.is_admin or access.club_role is not None
    query = select(ClubAnnouncement).where(ClubAnnouncement.club_id == club_id)
    if not sees_members:
        query = query.where(ClubAnnouncement.audience == AnnouncementAudience.PUBLIC)
    if audience is not None:
        query = query.where(ClubAnnouncement.audience == audience)
    items, total = _page(db, query, limit, offset)
    return to_announcement_out(db, items, viewer), total, sees_members


def campus_feed(
    db: Session,
    viewer: User,
    *,
    college_id: int | None,
    kind: AnnouncementKind | None,
    mine: bool,
    limit: int,
    offset: int,
    club_id: int | None = None,
    audience: AnnouncementAudience | None = None,
) -> tuple[list[AnnouncementOut], int]:
    """Announcements across active clubs, newest first.

    By default only public announcements (the campus-wide feed). With `mine`, the
    announcements of the viewer's own clubs (members-only ones included) and the public
    announcements of their favorite clubs. `club_id`, `audience`, `college_id` and `kind`
    narrow the list further.
    """
    query = (
        select(ClubAnnouncement)
        .join(Club, Club.id == ClubAnnouncement.club_id)
        .where(Club.is_active.is_(True))
    )
    if mine:
        member_ids = _member_club_ids(db, viewer)
        favorite_ids = select(ClubFavorite.club_id).where(ClubFavorite.user_id == viewer.id)
        query = query.where(
            or_(
                ClubAnnouncement.club_id.in_(member_ids) if member_ids else false(),
                and_(
                    ClubAnnouncement.club_id.in_(favorite_ids),
                    ClubAnnouncement.audience == AnnouncementAudience.PUBLIC,
                ),
            )
        )
    else:
        query = query.where(ClubAnnouncement.audience == AnnouncementAudience.PUBLIC)
    if college_id is not None:
        query = query.where(Club.college_id == college_id)
    if kind is not None:
        query = query.where(ClubAnnouncement.kind == kind)
    if club_id is not None:
        query = query.where(ClubAnnouncement.club_id == club_id)
    if audience is not None:
        query = query.where(ClubAnnouncement.audience == audience)
    items, total = _page(db, query, limit, offset)
    return to_announcement_out(db, items, viewer), total


def feed_clubs(db: Session, viewer: User, *, mine: bool, college_id: int | None) -> list[FeedClub]:
    """The clubs for the feed's club filter, by name.

    Campus-wide: every active club. My clubs: the active clubs the viewer joined or
    favorited. `college_id` keeps only that college's clubs (the selected tab).
    """
    query = select(Club).where(Club.is_active.is_(True))
    member_ids = _member_club_ids(db, viewer) if mine else set()
    if mine:
        favorite_ids = select(ClubFavorite.club_id).where(ClubFavorite.user_id == viewer.id)
        query = query.where(
            or_(Club.id.in_(member_ids) if member_ids else false(), Club.id.in_(favorite_ids))
        )
    if college_id is not None:
        query = query.where(Club.college_id == college_id)
    clubs = db.scalars(query.order_by(func.lower(Club.name))).all()
    return [FeedClub(id=c.id, name=c.name, is_member=c.id in member_ids) for c in clubs]


# ---------------------------------------------------------------- writing


def notify_announcement(db: Session, a: ClubAnnouncement, club: Club, author: User) -> None:
    """Queue notifications for a new announcement (members, plus fans if public)."""
    public = a.audience == AnnouncementAudience.PUBLIC
    recipients = club_audience(db, club.id, include_favorites=public, exclude_user_id=author.id)
    if a.kind == AnnouncementKind.VOLUNTEER_CALL:
        kind, title = NotificationKind.VOLUNTEER_CALL, f"Volunteer call from {club.name}: {a.title}"
    else:
        kind, title = NotificationKind.ANNOUNCEMENT, f"{club.name}: {a.title}"
    link = f"/pages/club.html?id={club.id}#announcements"
    add_notifications(db, recipients, kind, title, preview(a.body), link, club.id)


def create_announcement(
    db: Session, club_id: int, author: User, data: AnnouncementCreate
) -> AnnouncementOut:
    """An organiser posts an announcement as the club, notifying its audience."""
    require_club_permission(db, author, club_id, ClubPermission.MANAGE_EVENTS)
    club = get_visible_club(db, club_id, author)
    if not club.is_active:
        raise ConflictError("This club is inactive", reason="club_inactive")
    announcement = ClubAnnouncement(
        club_id=club_id,
        author_id=author.id,
        audience=data.audience,
        kind=data.kind,
        title=data.title,
        body=data.body,
        event_id=data.event_id,
    )
    db.add(announcement)
    db.flush()
    notify_announcement(db, announcement, club, author)
    db.commit()
    db.refresh(announcement)
    return to_announcement_out(db, [announcement], author)[0]


def _get(db: Session, club_id: int, announcement_id: int) -> ClubAnnouncement:
    a = db.get(ClubAnnouncement, announcement_id)
    if a is None or a.club_id != club_id:
        raise NotFoundError("Announcement not found")
    return a


def update_announcement(
    db: Session, club_id: int, announcement_id: int, actor: User, data: AnnouncementUpdate
) -> AnnouncementOut:
    """An organiser edits an announcement (no new notifications are sent)."""
    require_club_permission(db, actor, club_id, ClubPermission.MANAGE_EVENTS)
    a = _get(db, club_id, announcement_id)
    for field in ("title", "body", "audience", "kind"):
        value = getattr(data, field)
        if value is not None:
            setattr(a, field, value)
    if "event_id" in data.model_fields_set:
        a.event_id = data.event_id
    a.edited_at = utcnow()
    db.commit()
    db.refresh(a)
    return to_announcement_out(db, [a], actor)[0]


def delete_announcement(db: Session, club_id: int, announcement_id: int, actor: User) -> None:
    """An organiser removes an announcement."""
    require_club_permission(db, actor, club_id, ClubPermission.MANAGE_EVENTS)
    db.delete(_get(db, club_id, announcement_id))
    db.commit()
