"""The suggestion box: students send ideas to the administrators.

Students see only their own suggestions and the admins' answers; admins see all of
them, with the author, and move them through new -> under review -> planned / done /
declined. The student is notified when an admin changes the status or answers.
"""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.club_service.models import (
    GlobalRole,
    NotificationKind,
    Suggestion,
    SuggestionCategory,
    SuggestionStatus,
    User,
)
from services.club_service.schemas.suggestions import (
    SuggestionAuthor,
    SuggestionCreate,
    SuggestionOut,
    SuggestionReview,
)
from services.club_service.services.notifications import add_notifications
from shared.database import utcnow
from shared.errors import ConflictError, ForbiddenError, NotFoundError

DAILY_LIMIT = 10  # suggestions per student per 24 hours

STATUS_LABELS = {
    SuggestionStatus.NEW: "received",
    SuggestionStatus.UNDER_REVIEW: "under review",
    SuggestionStatus.PLANNED: "planned",
    SuggestionStatus.DONE: "done",
    SuggestionStatus.DECLINED: "not planned",
}


def to_out(suggestion: Suggestion, with_author: bool = False) -> SuggestionOut:
    """A suggestion as an API response (the author only for admins)."""
    author = suggestion.author
    return SuggestionOut(
        id=suggestion.id,
        category=suggestion.category,
        title=suggestion.title,
        body=suggestion.body,
        status=suggestion.status,
        admin_note=suggestion.admin_note,
        created_at=suggestion.created_at,
        reviewed_at=suggestion.reviewed_at,
        author=(
            SuggestionAuthor(id=author.id, full_name=author.full_name, email=author.email)
            if with_author and author
            else None
        ),
    )


def create(db: Session, student: User, data: SuggestionCreate) -> Suggestion:
    """A student sends a suggestion (at most DAILY_LIMIT a day)."""
    if student.role != GlobalRole.STUDENT:
        raise ForbiddenError("Only students can send suggestions")
    recent = db.scalar(
        select(func.count())
        .select_from(Suggestion)
        .where(
            Suggestion.user_id == student.id,
            Suggestion.created_at > utcnow() - timedelta(days=1),
        )
    )
    if recent and recent >= DAILY_LIMIT:
        raise ConflictError(
            f"You can send up to {DAILY_LIMIT} suggestions a day. Please try again tomorrow.",
            reason="too_many_suggestions",
        )
    suggestion = Suggestion(
        user_id=student.id, category=data.category, title=data.title, body=data.body
    )
    db.add(suggestion)
    db.commit()
    db.refresh(suggestion)
    return suggestion


def list_mine(db: Session, student: User) -> list[Suggestion]:
    """The student's own suggestions, newest first."""
    return list(
        db.scalars(
            select(Suggestion)
            .where(Suggestion.user_id == student.id)
            .order_by(Suggestion.created_at.desc())
        ).all()
    )


def list_all(
    db: Session,
    *,
    status: SuggestionStatus | None,
    category: SuggestionCategory | None,
    limit: int,
    offset: int,
) -> tuple[list[Suggestion], int, int]:
    """Admins: suggestions (newest first), the total, and how many are new."""
    query = select(Suggestion)
    if status is not None:
        query = query.where(Suggestion.status == status)
    if category is not None:
        query = query.where(Suggestion.category == category)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    new_count = (
        db.scalar(
            select(func.count())
            .select_from(Suggestion)
            .where(Suggestion.status == SuggestionStatus.NEW)
        )
        or 0
    )
    items = db.scalars(
        query.order_by(Suggestion.created_at.desc(), Suggestion.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return list(items), total, new_count


def review(db: Session, admin: User, suggestion_id: int, data: SuggestionReview) -> Suggestion:
    """Admins change the status or answer; the student is notified of any change."""
    suggestion = db.get(Suggestion, suggestion_id)
    if suggestion is None:
        raise NotFoundError("Suggestion not found")
    changed = []
    if data.status is not None and data.status != suggestion.status:
        suggestion.status = data.status
        changed.append(f"Status: {STATUS_LABELS[data.status]}")
    if data.admin_note is not None and data.admin_note != suggestion.admin_note:
        suggestion.admin_note = data.admin_note
        if data.admin_note:
            changed.append(data.admin_note)
    if changed:
        suggestion.reviewed_by_user_id = admin.id
        suggestion.reviewed_at = utcnow()
        add_notifications(
            db,
            [suggestion.user_id],
            NotificationKind.SUGGESTION_UPDATE,
            f"Your suggestion: {suggestion.title}",
            " · ".join(changed),
            "/pages/suggestions.html",
        )
    db.commit()
    db.refresh(suggestion)
    return suggestion
