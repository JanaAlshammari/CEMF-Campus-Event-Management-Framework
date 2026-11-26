"""FastAPI dependencies specific to the Club & Membership service.

This service owns the User table, so on top of verifying the JWT it reloads the
account on every request: a deactivated user (or a changed role) takes effect
immediately here instead of waiting for the token to expire.
"""

from fastapi import Depends
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.models import GlobalRole, User
from shared.auth import CurrentUser, get_current_user, get_optional_user
from shared.errors import ForbiddenError, UnauthorizedError


def get_active_user(
    current: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
) -> User:
    """Return the caller's User row; 401 if the account no longer exists or is deactivated."""
    user = db.get(User, current.id)
    if user is None or not user.is_active:
        raise UnauthorizedError("Your account is inactive or no longer exists")
    return user


def get_optional_active_user(
    current: CurrentUser | None = Depends(get_optional_user), db: Session = Depends(get_db)
) -> User | None:
    """Like `get_active_user`, but anonymous callers get None."""
    if current is None:
        return None
    user = db.get(User, current.id)
    return user if user is not None and user.is_active else None


def get_active_admin(user: User = Depends(get_active_user)) -> User:
    """Allow only active System Administrators (403 otherwise)."""
    if user.role != GlobalRole.ADMIN:
        raise ForbiddenError()
    return user
