"""The notifications center: list, unread count, mark as read."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_user
from services.club_service.models import User
from services.club_service.schemas.announcements import (
    MarkedRead,
    NotificationOut,
    NotificationPage,
    UnreadCount,
)
from services.club_service.services import notifications as notification_service

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationPage)
def list_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> NotificationPage:
    """Your notifications, newest first, with the unread count.

    You're notified when an application is accepted or rejected, and when a club you
    joined or favorited posts an announcement or volunteer call, or opens an event.
    """
    items, total = notification_service.list_notifications(db, user, unread_only, limit, offset)
    return NotificationPage(
        items=[notification_service.to_out(n) for n in items],
        total=total,
        limit=limit,
        offset=offset,
        unread_count=notification_service.unread_count(db, user),
    )


@router.get("/unread-count", response_model=UnreadCount)
def unread_count(
    user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> UnreadCount:
    """How many unread notifications you have (for the bell in the header)."""
    return UnreadCount(unread_count=notification_service.unread_count(db, user))


@router.post("/read-all", response_model=MarkedRead)
def mark_all_read(
    user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> MarkedRead:
    """Mark all your notifications as read."""
    return MarkedRead(updated=notification_service.mark_all_read(db, user))


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(
    notification_id: int, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> NotificationOut:
    """Mark one of your notifications as read."""
    return notification_service.to_out(notification_service.mark_read(db, user, notification_id))
