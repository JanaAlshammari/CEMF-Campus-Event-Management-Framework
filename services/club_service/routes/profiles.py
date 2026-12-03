"""Profile endpoints: your editable profile, other members' profiles and their posts."""

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_user
from services.club_service.models import User
from services.club_service.schemas.common import Page
from services.club_service.schemas.profiles import PostOut, ProfileOut, ProfileUpdate
from services.club_service.services import profiles as profile_service
from shared.errors import NotFoundError
from shared.storage import resolve_path

router = APIRouter(prefix="/profiles", tags=["profiles"])


@router.get("/me", response_model=ProfileOut)
def my_profile(user: User = Depends(get_active_user), db: Session = Depends(get_db)) -> ProfileOut:
    """Your own profile, including your email and favorite clubs."""
    return profile_service.get_profile(db, user.id, user)


@router.patch("/me", response_model=ProfileOut)
def update_my_profile(
    data: ProfileUpdate, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> ProfileOut:
    """Edit your name, major, college, department, bio, LinkedIn / X links and your
    10-digit National ID (used for volunteering records; `409 national_id_taken` if
    another account has it).

    LinkedIn and X links are checked and stored as https links (`@handle` works for X).
    """
    profile_service.update_profile(db, user, data)
    return profile_service.get_profile(db, user.id, user)


@router.put("/me/avatar", response_model=ProfileOut)
def upload_avatar(
    file: UploadFile = File(..., description="PNG or JPEG, max 2 MB"),
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> ProfileOut:
    """Upload or replace your profile photo (PNG/JPEG, max 2 MB)."""
    profile_service.set_avatar(db, user, file)
    return profile_service.get_profile(db, user.id, user)


@router.delete("/me/avatar", response_model=ProfileOut)
def delete_avatar(
    user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> ProfileOut:
    """Remove your profile photo."""
    profile_service.remove_avatar(db, user)
    return profile_service.get_profile(db, user.id, user)


@router.get("/{user_id}", response_model=ProfileOut)
def get_profile(
    user_id: int, viewer: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> ProfileOut:
    """A member's profile: name, major, college, bio, links, photo and clubs (logged-in
    users; no email, and the university ID and National ID only for admins)."""
    return profile_service.get_profile(db, user_id, viewer)


@router.get("/{user_id}/avatar", response_class=FileResponse)
def get_avatar(user_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """The profile photo. Public so `<img>` tags can load it; it reveals nothing else."""
    user = db.get(User, user_id)
    if user is None or not user.is_active or not user.avatar_path:
        raise NotFoundError("No profile photo")
    return FileResponse(resolve_path(user.avatar_path))


@router.get("/{user_id}/posts", response_model=Page[PostOut])
def get_user_posts(
    user_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    viewer: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> Page[PostOut]:
    """A member's club posts (newest first, public to logged-in users)."""
    items, total = profile_service.user_posts(db, user_id, viewer, limit, offset)
    return Page[PostOut](items=items, total=total, limit=limit, offset=offset)
