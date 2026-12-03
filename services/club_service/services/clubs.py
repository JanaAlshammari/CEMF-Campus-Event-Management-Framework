"""Club profiles, search, logos and president assignment."""

from datetime import datetime

from fastapi import UploadFile
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.club_service.models import (
    Club,
    ClubFavorite,
    ClubRole,
    College,
    Committee,
    GlobalRole,
    Membership,
    MembershipStatus,
    User,
)
from services.club_service.schemas.clubs import (
    ClubCreate,
    ClubOut,
    ClubProfileOut,
    ClubUpdate,
    Leader,
)
from services.club_service.schemas.users import UserBrief
from shared.auth import CLUB_ROLE_ORDER, ORGANISER_ROLES
from services.club_service.services.access import (
    ClubPermission,
    get_club_or_404,
    require_club_permission,
)
from shared.config import API_PREFIX
from shared.database import utcnow
from shared.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from shared.query import like_pattern
from shared.storage import delete_file, save_upload

LOGO_TYPES: list[str] = ["image/png", "image/jpeg"]
LOGO_MAX_MB: int = 2
_DUPLICATE_NAME = "A club with this name already exists"


def favorite_ids(db: Session, user_id: int, club_ids: list[int] | None = None) -> set[int]:
    """Ids of the clubs this user has favorited (optionally only among `club_ids`)."""
    query = select(ClubFavorite.club_id).where(ClubFavorite.user_id == user_id)
    if club_ids is not None:
        query = query.where(ClubFavorite.club_id.in_(club_ids))
    return set(db.scalars(query).all())


def ensure_college_exists(db: Session, college_id: int) -> None:
    """Validate a college id sent with a club (400 if it does not exist)."""
    if db.get(College, college_id) is None:
        raise BadRequestError("Unknown college", reason="unknown_college")


def applications_status(club: Club, now: datetime | None = None) -> str:
    """ "open", "not_open_yet" (before registration_start) or "closed" (after
    registration_end). Clubs without a window are always open."""
    now = now or utcnow()
    if club.registration_start is not None and now < club.registration_start:
        return "not_open_yet"
    if club.registration_end is not None and now >= club.registration_end:
        return "closed"
    return "open"


def to_club_out(db: Session, clubs: list[Club], viewer_id: int | None = None) -> list[ClubOut]:
    """Build ClubOut responses with member counts, presidents and the viewer's favorites
    (a fixed number of queries for any page size)."""
    if not clubs:
        return []
    ids = [c.id for c in clubs]
    now = utcnow()
    favorites = favorite_ids(db, viewer_id, ids) if viewer_id is not None else set()
    counts = dict(
        db.execute(
            select(Membership.club_id, func.count())
            .where(Membership.club_id.in_(ids), Membership.status == MembershipStatus.ACCEPTED)
            .group_by(Membership.club_id)
        ).all()
    )
    presidents = {
        club_id: user
        for club_id, user in db.execute(
            select(Membership.club_id, User)
            .join(User, User.id == Membership.user_id)
            .where(
                Membership.club_id.in_(ids),
                Membership.status == MembershipStatus.ACCEPTED,
                Membership.club_role == ClubRole.PRESIDENT,
            )
        ).all()
    }
    return [
        ClubOut(
            id=c.id,
            name=c.name,
            name_ar=c.name_ar,
            description=c.description,
            description_ar=c.description_ar,
            activities=c.activities,
            logo_url=f"{API_PREFIX}/clubs/{c.id}/logo" if c.logo_path else None,
            is_active=c.is_active,
            member_count=counts.get(c.id, 0),
            president=UserBrief.model_validate(presidents[c.id]) if c.id in presidents else None,
            founded_year=c.founded_year,
            college_id=c.college_id,
            college=c.college_ref.name if c.college_ref else c.college,
            college_short_name=c.college_ref.short_name if c.college_ref else "",
            college_name_ar=c.college_ref.name_ar if c.college_ref else "",
            department=c.department,
            achievements=c.achievements or [],
            leadership_history=c.leadership_history or [],
            is_favorite=c.id in favorites,
            registration_start=c.registration_start,
            registration_end=c.registration_end,
            applications_open=applications_status(c, now) == "open",
            applications_status=applications_status(c, now),
            created_at=c.created_at,
        )
        for c in clubs
    ]


def to_club_profile(db: Session, club: Club, viewer_id: int | None = None) -> ClubProfileOut:
    """The full profile: club data plus the current president, vice president and
    committee leaders."""
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.club_id == club.id,
            Membership.status == MembershipStatus.ACCEPTED,
            Membership.club_role.in_(ORGANISER_ROLES),
        )
    ).all()
    order = CLUB_ROLE_ORDER
    leaders = sorted(
        (
            Leader(
                user_id=user.id,
                full_name=user.full_name,
                club_role=membership.club_role,
                since=membership.role_since or membership.decided_at,
            )
            for membership, user in rows
        ),
        key=lambda leader: (order[leader.club_role], leader.full_name.lower()),
    )
    out = to_club_out(db, [club], viewer_id)[0]
    return ClubProfileOut(**out.model_dump(), leaders=leaders)


def list_clubs(
    db: Session,
    *,
    q: str | None,
    include_inactive: bool,
    limit: int,
    offset: int,
    college_id: int | None = None,
    favorites_of: int | None = None,
) -> tuple[list[Club], int]:
    """Search clubs by name, description or activities, optionally within one college
    and/or only the clubs a user has favorited."""
    query = select(Club)
    if not include_inactive:
        query = query.where(Club.is_active.is_(True))
    if college_id is not None:
        query = query.where(Club.college_id == college_id)
    if favorites_of is not None:
        query = query.where(
            Club.id.in_(select(ClubFavorite.club_id).where(ClubFavorite.user_id == favorites_of))
        )
    if q:
        pattern = like_pattern(q)
        query = query.where(
            or_(
                Club.name.ilike(pattern, escape="\\"),
                Club.name_ar.ilike(pattern, escape="\\"),
                Club.description.ilike(pattern, escape="\\"),
                Club.description_ar.ilike(pattern, escape="\\"),
                Club.activities.ilike(pattern, escape="\\"),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(query.order_by(Club.name).limit(limit).offset(offset)).all()
    return list(items), total


def get_visible_club(db: Session, club_id: int, viewer: User | None) -> Club:
    """Return a club; inactive clubs are only visible to admins (404 for everyone else)."""
    club = get_club_or_404(db, club_id)
    if not club.is_active and (viewer is None or viewer.role != GlobalRole.ADMIN):
        raise NotFoundError("Club not found")
    return club


def create_club(db: Session, data: ClubCreate) -> Club:
    """Admin creates a club and optionally assigns its president in the same transaction."""
    _ensure_name_free(db, data.name)
    if data.college_id is not None:
        ensure_college_exists(db, data.college_id)
    club = Club(
        name=data.name,
        name_ar=data.name_ar,
        description=data.description,
        description_ar=data.description_ar,
        activities=data.activities,
        founded_year=data.founded_year,
        college_id=data.college_id,
        college="" if data.college_id is not None else data.college,
        department=data.department,
        achievements=[a.model_dump() for a in data.achievements],
        leadership_history=[leader.model_dump() for leader in data.leadership_history],
        registration_start=data.registration_start,
        registration_end=data.registration_end,
    )
    db.add(club)
    try:
        db.flush()
        if data.president_user_id is not None:
            _set_president(db, club, data.president_user_id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(_DUPLICATE_NAME) from exc
    except Exception:
        db.rollback()
        raise
    db.refresh(club)
    return club


def update_club(db: Session, club_id: int, data: ClubUpdate, actor: User) -> Club:
    """President or admin edits the club profile; only admins may (de)activate a club."""
    require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
    club = get_club_or_404(db, club_id)
    if data.is_active is not None and actor.role != GlobalRole.ADMIN:
        raise ForbiddenError("Only an administrator can activate or deactivate a club")

    if data.name is not None and data.name.lower() != club.name.lower():
        _ensure_name_free(db, data.name)
    for field in (
        "name",
        "name_ar",
        "description",
        "description_ar",
        "activities",
        "college",
        "department",
        "is_active",
    ):
        value = getattr(data, field)
        if value is not None:
            setattr(club, field, value)
    if "founded_year" in data.model_fields_set:  # null clears it
        club.founded_year = data.founded_year
    if "college_id" in data.model_fields_set:  # null unlinks the college
        if data.college_id is not None:
            ensure_college_exists(db, data.college_id)
            club.college = ""  # the linked college replaces the old free-text name
        club.college_id = data.college_id
    if data.achievements is not None:
        club.achievements = [a.model_dump() for a in data.achievements]
    if data.leadership_history is not None:
        club.leadership_history = [leader.model_dump() for leader in data.leadership_history]
    fields = data.model_fields_set
    start = data.registration_start if "registration_start" in fields else club.registration_start
    end = data.registration_end if "registration_end" in fields else club.registration_end
    if start is not None and end is not None and end <= start:
        raise BadRequestError(
            "The application window must end after it starts", reason="registration_window"
        )
    club.registration_start, club.registration_end = start, end
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(_DUPLICATE_NAME) from exc
    db.refresh(club)
    return club


def set_logo(db: Session, club_id: int, upload: UploadFile, actor: User) -> Club:
    """Validate and store a new club logo (PNG/JPEG, max 2 MB), replacing the old file."""
    require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
    club = get_club_or_404(db, club_id)
    new_path = save_upload(upload, subdir="logos", allowed_types=LOGO_TYPES, max_mb=LOGO_MAX_MB)
    old_path, club.logo_path = club.logo_path, new_path
    db.commit()
    delete_file(old_path)
    db.refresh(club)
    return club


def assign_president(db: Session, club_id: int, user_id: int) -> Club:
    """Admin makes `user_id` the club president; the previous president becomes a member."""
    club = get_club_or_404(db, club_id)
    try:
        _set_president(db, club, user_id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("The club president was changed by another request, try again") from exc
    db.refresh(club)
    return club


def _set_president(db: Session, club: Club, user_id: int) -> None:
    """Make `user_id` president of `club` within the current transaction (no commit)."""
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found")
    if user.role != GlobalRole.STUDENT or not user.is_active:
        raise BadRequestError("A club president must be an active student account")

    current = db.scalar(
        select(Membership).where(
            Membership.club_id == club.id,
            Membership.status == MembershipStatus.ACCEPTED,
            Membership.club_role == ClubRole.PRESIDENT,
        )
    )
    if current is not None and current.user_id == user_id:
        return
    if current is not None:
        _record_past_president(db, club, current)
        current.club_role = ClubRole.MEMBER
        current.role_since = utcnow()
        db.flush()  # free the "one president per club" slot before assigning the new one

    membership = db.scalar(
        select(Membership).where(
            Membership.club_id == club.id,
            Membership.user_id == user_id,
            Membership.status.in_([MembershipStatus.PENDING, MembershipStatus.ACCEPTED]),
        )
    )
    if membership is None:
        membership = Membership(user_id=user_id, club_id=club.id)
        db.add(membership)
    membership.status = MembershipStatus.ACCEPTED
    membership.club_role = ClubRole.PRESIDENT
    # a committee leader who becomes president no longer leads a committee
    db.execute(
        update(Committee)
        .where(Committee.club_id == club.id, Committee.leader_user_id == user_id)
        .values(leader_user_id=None)
    )
    membership.decided_at = membership.decided_at or utcnow()
    membership.role_since = utcnow()
    db.flush()


def _record_past_president(db: Session, club: Club, membership: Membership) -> None:
    """Add the outgoing president to the club's leadership history (newest first)."""
    person = db.get(User, membership.user_id)
    started = (membership.role_since or membership.decided_at or utcnow()).year
    ended = utcnow().year
    term = str(started) if started == ended else f"{started}–{ended}"
    entry = {
        "name": person.full_name if person else "Former president",
        "role": "President",
        "term": term,
    }
    club.leadership_history = [entry, *(club.leadership_history or [])]


def _ensure_name_free(db: Session, name: str) -> None:
    """Raise 409 if another club already uses this name (case-insensitive)."""
    exists = db.scalar(select(Club.id).where(func.lower(Club.name) == name.lower()))
    if exists is not None:
        raise ConflictError(_DUPLICATE_NAME)
