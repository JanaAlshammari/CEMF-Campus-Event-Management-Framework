"""Suggestion box: students send ideas, admins review them."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_admin, get_active_user
from services.club_service.models import SuggestionCategory, SuggestionStatus, User
from services.club_service.schemas.suggestions import (
    SuggestionCreate,
    SuggestionOut,
    SuggestionPage,
    SuggestionReview,
)
from services.club_service.services import suggestions as suggestion_service

router = APIRouter(prefix="/suggestions", tags=["suggestions"])


@router.post("", response_model=SuggestionOut, status_code=status.HTTP_201_CREATED)
def send_suggestion(
    data: SuggestionCreate, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> SuggestionOut:
    """**Students:** send a suggestion to the administrators (`category`: `event_idea`,
    `interest_team`, `new_club`, `site_improvement` or `other`). At most 10 a day
    (`409 too_many_suggestions`)."""
    return suggestion_service.to_out(suggestion_service.create(db, user, data))


@router.get("/me", response_model=list[SuggestionOut])
def my_suggestions(
    user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> list[SuggestionOut]:
    """Your suggestions with their status and the admins' answers, newest first."""
    return [suggestion_service.to_out(s) for s in suggestion_service.list_mine(db, user)]


@router.get("", response_model=SuggestionPage)
def list_suggestions(
    status_filter: SuggestionStatus | None = Query(default=None, alias="status"),
    category: SuggestionCategory | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(get_active_admin),
    db: Session = Depends(get_db),
) -> SuggestionPage:
    """**Admin:** all suggestions with their authors (filter by `status` and `category`)."""
    items, total, new_count = suggestion_service.list_all(
        db, status=status_filter, category=category, limit=limit, offset=offset
    )
    return SuggestionPage(
        items=[suggestion_service.to_out(s, with_author=True) for s in items],
        total=total,
        new_count=new_count,
        limit=limit,
        offset=offset,
    )


@router.patch("/{suggestion_id}", response_model=SuggestionOut)
def review_suggestion(
    suggestion_id: int,
    data: SuggestionReview,
    admin: User = Depends(get_active_admin),
    db: Session = Depends(get_db),
) -> SuggestionOut:
    """**Admin:** change the status (`new`, `under_review`, `planned`, `done`, `declined`)
    and/or answer with `admin_note`. The student is notified."""
    suggestion = suggestion_service.review(db, admin, suggestion_id, data)
    return suggestion_service.to_out(suggestion, with_author=True)
