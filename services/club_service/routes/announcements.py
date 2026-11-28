"""Club announcements (public or members-only) and the campus-wide feed."""

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_user
from services.club_service.models import AnnouncementAudience, AnnouncementKind, User
from services.club_service.schemas.announcements import (
    AnnouncementCreate,
    AnnouncementOut,
    AnnouncementUpdate,
    FeedClub,
)
from services.club_service.schemas.common import Page
from services.club_service.services import announcements as announcement_service

router = APIRouter(tags=["announcements"])


class ClubAnnouncementPage(Page[AnnouncementOut]):
    """A club's announcements; `includes_members_only` is true for members and admins."""

    includes_members_only: bool


@router.get("/announcements", response_model=Page[AnnouncementOut])
def campus_feed(
    college_id: int | None = Query(default=None, description="Only clubs of this college"),
    kind: AnnouncementKind | None = Query(default=None, description="general, workshop, ..."),
    club_id: int | None = Query(default=None, description="Only this club's announcements"),
    audience: AnnouncementAudience | None = Query(
        default=None, description="public or members (members-only exist only with mine=true)"
    ),
    mine: bool = Query(
        default=False,
        description="Your clubs' announcements (members-only included) and your favorite "
        "clubs' public ones, instead of the campus-wide public feed",
    ),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    viewer: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> Page[AnnouncementOut]:
    """The campus feed: **public** announcements of all active clubs, newest first."""
    items, total = announcement_service.campus_feed(
        db,
        viewer,
        college_id=college_id,
        kind=kind,
        mine=mine,
        limit=limit,
        offset=offset,
        club_id=club_id,
        audience=audience,
    )
    return Page[AnnouncementOut](items=items, total=total, limit=limit, offset=offset)


@router.get("/announcements/clubs", response_model=list[FeedClub])
def feed_clubs(
    mine: bool = Query(default=False, description="Only clubs you joined or favorited"),
    college_id: int | None = Query(default=None, description="Only clubs of this college"),
    viewer: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> list[FeedClub]:
    """Clubs for the feed's club filter: all active clubs, or (`mine`) the ones you joined
    or favorited, by name."""
    return announcement_service.feed_clubs(db, viewer, mine=mine, college_id=college_id)


@router.get("/clubs/{club_id}/announcements", response_model=ClubAnnouncementPage)
def club_announcements(
    club_id: int,
    audience: AnnouncementAudience | None = Query(
        default=None, description="Only public, or only members-only (members and admins)"
    ),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    viewer: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> ClubAnnouncementPage:
    """A club's announcements. Everyone sees public ones; members also see members-only."""
    items, total, members = announcement_service.list_club_announcements(
        db, club_id, viewer, limit, offset, audience
    )
    return ClubAnnouncementPage(
        items=items, total=total, limit=limit, offset=offset, includes_members_only=members
    )


@router.post(
    "/clubs/{club_id}/announcements",
    response_model=AnnouncementOut,
    status_code=status.HTTP_201_CREATED,
)
def create_announcement(
    club_id: int,
    data: AnnouncementCreate,
    author: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> AnnouncementOut:
    """**President, Committee Leader or Admin:** post an announcement as the club.

    `public` reaches every student (club page + campus feed) and notifies members and
    students who favorited the club; `members` is seen by, and notifies, members only.
    """
    return announcement_service.create_announcement(db, club_id, author, data)


@router.patch("/clubs/{club_id}/announcements/{announcement_id}", response_model=AnnouncementOut)
def update_announcement(
    club_id: int,
    announcement_id: int,
    data: AnnouncementUpdate,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> AnnouncementOut:
    """**President, Committee Leader or Admin:** edit an announcement (no new notifications)."""
    return announcement_service.update_announcement(db, club_id, announcement_id, actor, data)


@router.delete(
    "/clubs/{club_id}/announcements/{announcement_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_announcement(
    club_id: int,
    announcement_id: int,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> Response:
    """**President, Committee Leader or Admin:** remove an announcement."""
    announcement_service.delete_announcement(db, club_id, announcement_id, actor)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
