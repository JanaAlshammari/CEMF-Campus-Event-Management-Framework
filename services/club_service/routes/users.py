"""User management endpoints (System Administrator only, except reading your own profile)."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_admin, get_active_user
from services.club_service.models import GlobalRole, User
from services.club_service.schemas.common import Page
from services.club_service.schemas.users import UserCreate, UserOut, UserUpdate
from services.club_service.services import users as user_service
from shared.errors import ForbiddenError

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=Page[UserOut])
def list_users(
    q: str | None = Query(
        default=None, max_length=100, description="Name, email, university ID or National ID"
    ),
    role: GlobalRole | None = None,
    is_active: bool | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(get_active_admin),
    db: Session = Depends(get_db),
) -> Page[UserOut]:
    """**Admin:** search and list user accounts."""
    items, total = user_service.list_users(
        db, q=q, role=role, is_active=is_active, limit=limit, offset=offset
    )
    return Page[UserOut](
        items=[UserOut.model_validate(u) for u in items], total=total, limit=limit, offset=offset
    )


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    data: UserCreate, _: User = Depends(get_active_admin), db: Session = Depends(get_db)
) -> User:
    """**Admin:** create an account with any global role (`student` or `admin`)."""
    return user_service.create_user(db, data)


@router.get("/{user_id}", response_model=UserOut)
def get_user(
    user_id: int, actor: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> User:
    """Get a user. Admins can read anyone; other users can only read themselves."""
    if actor.role != GlobalRole.ADMIN and actor.id != user_id:
        raise ForbiddenError()
    return user_service.get_user(db, user_id)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    data: UserUpdate,
    admin: User = Depends(get_active_admin),
    db: Session = Depends(get_db),
) -> User:
    """**Admin:** update a user, change their global role, reset their password,
    or deactivate them (`is_active: false`)."""
    return user_service.update_user(db, user_id, data, acting_admin_id=admin.id)
