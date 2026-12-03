"""The notifications center: list, unread count, mark as read."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_user
from services.club_service.models import User
from services.club_service.schemas.announcements import (
    MarkedRead,
    NotificationCategory,
    NotificationOut,
    NotificationPage,
    NotificationSummary,
    UnreadCount,
)
from services.club_service.services import notifications as notification_service

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationPage)
def list_notifications(
    unread_only: bool = Query(default=False),
    category: NotificationCategory | None = Query(
        default=None,
        description="clubs (your clubs & committees), followed (favorited clubs), events "
        "(events & certificates), bookings, other",
    ),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> NotificationPage:
    """Your notifications, newest first, with the unread count.

    You're notified when an application is accepted or rejected, and when a club you
    joined or favorited posts an announcement or volunteer call, or opens an event.
    """
    items, total = notification_service.list_notifications(
        db, user, unread_only, limit, offset, category
    )
    member_clubs = notification_service.member_club_ids(db, user)
    return NotificationPage(
        items=[notification_service.to_out(n, member_clubs) for n in items],
        total=total,
        limit=limit,
        offset=offset,
        unread_count=notification_service.unread_count(db, user),
    )


@router.get("/summary", response_model=NotificationSummary)
def notification_summary(
    user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> NotificationSummary:
    """How many notifications (and unread) each category has, for the page's tabs."""
    return NotificationSummary(
        unread_count=notification_service.unread_count(db, user),
        categories=notification_service.category_summary(db, user),
    )


@router.get("/unread-count", response_model=UnreadCount)
def unread_count(
    user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> UnreadCount:
    """How many unread notifications you have (for the bell in the header)."""
    return UnreadCount(unread_count=notification_service.unread_count(db, user))


@router.post("/read-all", response_model=MarkedRead)
def mark_all_read(
    category: NotificationCategory | None = Query(default=None, description="Only this tab"),
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> MarkedRead:
    """Mark all your notifications (or one category's) as read."""
    return MarkedRead(updated=notification_service.mark_all_read(db, user, category))


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(
    notification_id: int, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> NotificationOut:
    """Mark one of your notifications as read."""
    notification = notification_service.mark_read(db, user, notification_id)
    return notification_service.to_out(notification, notification_service.member_club_ids(db, user))
