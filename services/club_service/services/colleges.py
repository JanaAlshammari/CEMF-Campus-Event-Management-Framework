"""Colleges (Clubs page tabs) and favorite clubs."""

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.club_service.models import Club, ClubFavorite, College, User
from services.club_service.schemas.colleges import CollegeCreate, CollegeOut, CollegeUpdate
from services.club_service.services.clubs import get_visible_club
from shared.errors import ConflictError, NotFoundError

_DUPLICATE_NAME = "A college with this name already exists"


# ---------------------------------------------------------------- colleges


def list_colleges(db: Session, *, include_inactive_clubs: bool = False) -> list[CollegeOut]:
    """All colleges in tab order, each with its number of (active) clubs."""
    count_query = select(Club.college_id, func.count()).where(Club.college_id.is_not(None))
    if not include_inactive_clubs:
        count_query = count_query.where(Club.is_active.is_(True))
    counts = dict(db.execute(count_query.group_by(Club.college_id)).all())
    colleges = db.scalars(select(College).order_by(College.sort_order, College.name)).all()
    return [
        CollegeOut.model_validate(c).model_copy(update={"club_count": counts.get(c.id, 0)})
        for c in colleges
    ]


def get_college_or_404(db: Session, college_id: int) -> College:
    """Return the college or raise 404."""
    college = db.get(College, college_id)
    if college is None:
        raise NotFoundError("College not found")
    return college


def create_college(db: Session, data: CollegeCreate) -> College:
    """Admin adds a college; names are unique regardless of letter case."""
    college = College(**data.model_dump())
    db.add(college)
    _commit_unique(db)
    db.refresh(college)
    return college


def update_college(db: Session, college_id: int, data: CollegeUpdate) -> College:
    """Admin renames or reorders a college."""
    college = get_college_or_404(db, college_id)
    for field, value in data.model_dump(exclude_none=True).items():
        setattr(college, field, value)
    _commit_unique(db)
    db.refresh(college)
    return college


def delete_college(db: Session, college_id: int) -> None:
    """Admin removes a college that has no clubs (move its clubs first: 409 otherwise)."""
    college = get_college_or_404(db, college_id)
    clubs = db.scalar(select(func.count()).where(Club.college_id == college.id)) or 0
    if clubs:
        raise ConflictError(
            f"This college still has {clubs} club{'s' if clubs != 1 else ''}. "
            "Move them to another college first.",
            reason="college_has_clubs",
        )
    db.delete(college)
    db.commit()


def _commit_unique(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(_DUPLICATE_NAME) from exc


# ---------------------------------------------------------------- favorites


def add_favorite(db: Session, club_id: int, user: User) -> None:
    """Bookmark a club (no membership needed). Doing it twice is harmless."""
    get_visible_club(db, club_id, user)  # 404 for unknown or (non-admin) inactive clubs
    db.execute(
        insert(ClubFavorite)
        .values(user_id=user.id, club_id=club_id)
        .on_conflict_do_nothing(index_elements=["user_id", "club_id"])
    )
    db.commit()


def remove_favorite(db: Session, club_id: int, user: User) -> None:
    """Remove a bookmark. Removing one that doesn't exist is harmless."""
    db.execute(
        delete(ClubFavorite).where(ClubFavorite.user_id == user.id, ClubFavorite.club_id == club_id)
    )
    db.commit()
