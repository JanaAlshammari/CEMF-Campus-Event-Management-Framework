"""Admin user management."""

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.club_service.models import GlobalRole, User
from services.club_service.schemas.users import UserCreate, UserUpdate
from services.club_service.services.auth import (
    create_user_record,
    ensure_national_id_free,
    ensure_unique_identity,
)
from shared.errors import BadRequestError, ConflictError, NotFoundError
from shared.query import like_pattern
from shared.security import hash_password


def get_user(db: Session, user_id: int) -> User:
    """Return a user or raise 404."""
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found")
    return user


def list_users(
    db: Session,
    *,
    q: str | None,
    role: GlobalRole | None,
    is_active: bool | None,
    limit: int,
    offset: int,
) -> tuple[list[User], int]:
    """Search users by name/email/university ID/National ID with optional filters."""
    query = select(User)
    if q:
        pattern = like_pattern(q)
        query = query.where(
            or_(
                User.full_name.ilike(pattern, escape="\\"),
                User.email.ilike(pattern, escape="\\"),
                User.university_id.ilike(pattern, escape="\\"),
                User.national_id.ilike(pattern, escape="\\"),
            )
        )
    if role is not None:
        query = query.where(User.role == role)
    if is_active is not None:
        query = query.where(User.is_active == is_active)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(query.order_by(User.id).limit(limit).offset(offset)).all()
    return list(items), total


def create_user(db: Session, data: UserCreate) -> User:
    """Admin creates an account with any global role."""
    return create_user_record(
        db,
        email=data.email,
        full_name=data.full_name,
        password=data.password,
        university_id=data.university_id,
        role=data.role,
        national_id=data.national_id,
    )


def update_user(db: Session, user_id: int, data: UserUpdate, acting_admin_id: int) -> User:
    """Admin updates a user. Admins cannot demote or deactivate themselves (prevents lock-out)."""
    user = get_user(db, user_id)
    fields = data.model_fields_set

    if user.id == acting_admin_id:
        if data.is_active is False:
            raise BadRequestError("You cannot deactivate your own account")
        if data.role is not None and data.role != GlobalRole.ADMIN:
            raise BadRequestError("You cannot remove your own admin role")

    if "university_id" in fields and data.university_id != user.university_id:
        ensure_unique_identity(
            db, email=user.email, university_id=data.university_id, exclude_user_id=user.id
        )
        user.university_id = data.university_id
    if "national_id" in fields and data.national_id != user.national_id:
        ensure_national_id_free(db, data.national_id, exclude_user_id=user.id)
        user.national_id = data.national_id
    if data.full_name is not None:
        user.full_name = data.full_name
    if data.role is not None:
        user.role = data.role
    if data.is_active is not None:
        user.is_active = data.is_active
    if data.password is not None:
        user.password_hash = hash_password(data.password)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            "An account with this university ID or National ID already exists"
        ) from exc
    db.refresh(user)
    return user
