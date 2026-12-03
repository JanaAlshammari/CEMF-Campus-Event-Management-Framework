"""Authentication endpoints: register, login, current user."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_user
from services.club_service.models import User
from services.club_service.schemas.memberships import MeOut
from services.club_service.schemas.users import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from services.club_service.services import auth as auth_service
from services.club_service.services import memberships as membership_service
from services.club_service.services.profiles import avatar_url

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(data: RegisterRequest, db: Session = Depends(get_db)) -> User:
    """Register a new **Student** account. Emails and university IDs must be unique (409)."""
    return auth_service.register_student(db, data)


@router.post("/login", response_model=TokenResponse)
def login(data: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Log in and receive a JWT valid for 8 hours.

    Any failure returns the same `401 Invalid email or password` message.
    """
    token, expires_in, user = auth_service.login(db, data.email, data.password)
    return TokenResponse(
        access_token=token, expires_in=expires_in, user=UserOut.model_validate(user)
    )


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(get_active_user), db: Session = Depends(get_db)) -> MeOut:
    """Return the logged-in user and their club memberships (with club roles)."""
    memberships = membership_service.list_my_memberships(db, user)
    return MeOut(
        **UserOut.model_validate(user).model_dump(),
        avatar_url=avatar_url(user),
        memberships=[membership_service.to_membership_out(m) for m in memberships],
    )
