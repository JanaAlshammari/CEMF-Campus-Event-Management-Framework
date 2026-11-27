"""Club endpoints: browse/search, profile management, logo, president, access check."""

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_admin, get_active_user
from services.club_service.models import GlobalRole, User
from services.club_service.schemas.clubs import (
    ClubAccessOut,
    ClubCreate,
    ClubOut,
    ClubProfileOut,
    ClubUpdate,
    FavoriteOut,
    PresidentAssign,
)
from services.club_service.schemas.common import Page
from services.club_service.services import clubs as club_service
from services.club_service.services import colleges as college_service
from services.club_service.services.access import ClubAccess, resolve_club_access
from shared.errors import NotFoundError
from shared.storage import resolve_path

router = APIRouter(prefix="/clubs", tags=["clubs"])


def access_to_out(access: ClubAccess) -> ClubAccessOut:
    """Convert a resolved ClubAccess into its response schema."""
    return ClubAccessOut(
        club_id=access.club_id,
        club_name=access.club_name,
        user_id=access.user_id,
        global_role=access.global_role,
        club_is_active=access.club_is_active,
        membership_status=access.membership_status,
        club_role=access.club_role,
        can_manage_events=access.can_manage_events,
        can_review_applications=access.can_review_applications,
        can_manage_club=access.can_manage_club,
    )


@router.get("", response_model=Page[ClubOut])
def list_clubs(
    q: str | None = Query(default=None, max_length=100, description="Search name/description"),
    include_inactive: bool = Query(default=False, description="Admins only"),
    college_id: int | None = Query(default=None, description="Only clubs of this college"),
    favorites: bool = Query(default=False, description="Only the caller's favorite clubs"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    viewer: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> Page[ClubOut]:
    """Browse and search active clubs (logged-in users, FR-CLB-02), optionally by
    college (`college_id`) or only your favorites (`favorites=true`). Each club says
    whether you favorited it (`is_favorite`). Admins may also include inactive clubs.
    """
    show_inactive = include_inactive and viewer.role == GlobalRole.ADMIN
    items, total = club_service.list_clubs(
        db,
        q=q,
        include_inactive=show_inactive,
        limit=limit,
        offset=offset,
        college_id=college_id,
        favorites_of=viewer.id if favorites else None,
    )
    return Page[ClubOut](
        items=club_service.to_club_out(db, items, viewer.id),
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ClubOut, status_code=status.HTTP_201_CREATED)
def create_club(
    data: ClubCreate, _: User = Depends(get_active_admin), db: Session = Depends(get_db)
) -> ClubOut:
    """**Admin:** create a club, optionally assigning its president (`president_user_id`)."""
    club = club_service.create_club(db, data)
    return club_service.to_club_out(db, [club])[0]


@router.get("/{club_id}", response_model=ClubProfileOut)
def get_club(
    club_id: int,
    viewer: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> ClubProfileOut:
    """The full club profile: description, founded year, college/department,
    achievements, current leadership and past leaders (logged-in users; inactive
    clubs are visible to admins only)."""
    club = club_service.get_visible_club(db, club_id, viewer)
    return club_service.to_club_profile(db, club, viewer.id)


@router.put("/{club_id}/favorite", response_model=FavoriteOut)
def add_favorite(
    club_id: int, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> FavoriteOut:
    """Add the club to your favorites. No membership needed; repeating it is harmless.

    You will be notified about the announcements and events of your favorite clubs.
    """
    college_service.add_favorite(db, club_id, user)
    return FavoriteOut(club_id=club_id, is_favorite=True)


@router.delete("/{club_id}/favorite", response_model=FavoriteOut)
def remove_favorite(
    club_id: int, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> FavoriteOut:
    """Remove the club from your favorites (harmless if it wasn't one)."""
    college_service.remove_favorite(db, club_id, user)
    return FavoriteOut(club_id=club_id, is_favorite=False)


@router.patch("/{club_id}", response_model=ClubOut)
def update_club(
    club_id: int,
    data: ClubUpdate,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> ClubOut:
    """**President/Admin:** edit the club profile. Only admins may change `is_active`."""
    club = club_service.update_club(db, club_id, data, actor)
    return club_service.to_club_out(db, [club])[0]


@router.put("/{club_id}/logo", response_model=ClubOut)
def upload_logo(
    club_id: int,
    file: UploadFile = File(..., description="PNG or JPEG, max 2 MB"),
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> ClubOut:
    """**President/Admin:** upload or replace the club logo (PNG/JPEG, max 2 MB)."""
    club = club_service.set_logo(db, club_id, file, actor)
    return club_service.to_club_out(db, [club])[0]


@router.get("/{club_id}/logo", response_class=FileResponse)
def get_logo(club_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """Download the club logo image.

    Left public on purpose: browsers load it with a plain `<img>` tag, which
    cannot send an Authorization header. It exposes no club data beyond the image.
    """
    club = club_service.get_visible_club(db, club_id, viewer=None)
    if not club.logo_path:
        raise NotFoundError("This club has no logo")
    return FileResponse(resolve_path(club.logo_path))


@router.put("/{club_id}/president", response_model=ClubOut)
def assign_president(
    club_id: int,
    data: PresidentAssign,
    _: User = Depends(get_active_admin),
    db: Session = Depends(get_db),
) -> ClubOut:
    """**Admin:** assign the club president. The previous president becomes a regular member."""
    club = club_service.assign_president(db, club_id, data.user_id)
    return club_service.to_club_out(db, [club])[0]


@router.get("/{club_id}/access", response_model=ClubAccessOut)
def get_my_access(
    club_id: int, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> ClubAccessOut:
    """Return the caller's **global role and club role** for this club.

    Other services call this (forwarding the user's token) to decide whether the
    user may manage the club's events (`can_manage_events`) or the club itself
    (`can_manage_club`).
    """
    return access_to_out(resolve_club_access(db, user, club_id))
