"""Club profiles, search, logos and president assignment."""

from fastapi import UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.club_service.models import (
    Club,
    ClubRole,
    GlobalRole,
    Membership,
    MembershipStatus,
    User,
)
from services.club_service.schemas.clubs import ClubCreate, ClubOut, ClubUpdate
from services.club_service.schemas.users import UserBrief
from services.club_service.services.access import (
    ClubPermission,
    get_club_or_404,
    require_club_permission,
)
from services.club_service.services.users import escape_like
from shared.config import API_PREFIX
from shared.database import utcnow
from shared.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from shared.storage import delete_file, save_upload

LOGO_TYPES: list[str] = ["image/png", "image/jpeg"]
LOGO_MAX_MB: int = 2
_DUPLICATE_NAME = "A club with this name already exists"


def to_club_out(db: Session, clubs: list[Club]) -> list[ClubOut]:
    """Build ClubOut responses with member counts and presidents (2 queries for any page size)."""
    if not clubs:
        return []
    ids = [c.id for c in clubs]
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
            description=c.description,
            activities=c.activities,
            logo_url=f"{API_PREFIX}/clubs/{c.id}/logo" if c.logo_path else None,
            is_active=c.is_active,
            member_count=counts.get(c.id, 0),
            president=UserBrief.model_validate(presidents[c.id]) if c.id in presidents else None,
            created_at=c.created_at,
        )
        for c in clubs
    ]


def list_clubs(
    db: Session, *, q: str | None, include_inactive: bool, limit: int, offset: int
) -> tuple[list[Club], int]:
    """Search clubs by name, description or activities."""
    query = select(Club)
    if not include_inactive:
        query = query.where(Club.is_active.is_(True))
    if q:
        pattern = f"%{escape_like(q.strip())}%"
        query = query.where(
            or_(
                Club.name.ilike(pattern, escape="\\"),
                Club.description.ilike(pattern, escape="\\"),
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
    club = Club(name=data.name, description=data.description, activities=data.activities)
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
    for field in ("name", "description", "activities", "is_active"):
        value = getattr(data, field)
        if value is not None:
            setattr(club, field, value)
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
        current.club_role = ClubRole.MEMBER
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
    membership.decided_at = membership.decided_at or utcnow()
    db.flush()


def _ensure_name_free(db: Session, name: str) -> None:
    """Raise 409 if another club already uses this name (case-insensitive)."""
    exists = db.scalar(select(Club.id).where(func.lower(Club.name) == name.lower()))
    if exists is not None:
        raise ConflictError(_DUPLICATE_NAME)
