"""Club member list and the club posts feed (public to read, members post)."""

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_user
from services.club_service.models import User
from services.club_service.schemas.common import Page
from services.club_service.schemas.profiles import PostCreate, PostOut, PostUpdate, RosterMember
from services.club_service.services import profiles as profile_service

router = APIRouter(prefix="/clubs/{club_id}", tags=["club posts"])


@router.get("/roster", response_model=list[RosterMember])
def club_roster(
    club_id: int, viewer: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> list[RosterMember]:
    """The club's members (president, committee leaders, members) with links to their
    profiles. Logged-in users; names and majors only, no contact details."""
    return profile_service.club_roster(db, club_id, viewer)


@router.get("/posts", response_model=Page[PostOut])
def list_posts(
    club_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    viewer: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> Page[PostOut]:
    """The club feed, newest first. Every logged-in user can read it."""
    items, total = profile_service.list_club_posts(db, club_id, viewer, limit, offset)
    return Page[PostOut](items=items, total=total, limit=limit, offset=offset)


@router.post("/posts", response_model=PostOut, status_code=status.HTTP_201_CREATED)
def create_post(
    club_id: int,
    data: PostCreate,
    author: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> PostOut:
    """**Members:** share a post in the club (Arabic or English, max 2000 characters).

    Posts are public to all logged-in students; non-members get `403 members_only`.
    """
    return profile_service.create_post(db, club_id, author, data)


@router.patch("/posts/{post_id}", response_model=PostOut)
def update_post(
    club_id: int,
    post_id: int,
    data: PostUpdate,
    viewer: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> PostOut:
    """**Author:** edit your post (marked as edited)."""
    return profile_service.update_post(db, club_id, post_id, viewer, data)


@router.delete("/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_post(
    club_id: int,
    post_id: int,
    viewer: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> Response:
    """**Author, President, Committee Leader or Admin:** remove a post."""
    profile_service.delete_post(db, club_id, post_id, viewer)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
