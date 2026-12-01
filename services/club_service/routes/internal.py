"""Internal service-to-service endpoints.

These are **not** for browsers. Every route requires the ``X-Service-Key``
header (``INTERNAL_SERVICE_KEY``); without a correct key the response is 403.
They expose only what other services need, e.g. the student's name for a
certificate generated in the background (when no user token is available to
forward), and accept narrowly scoped reports such as "this event was published"
(which notifies the club's members and fans).
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.models import User
from services.club_service.routes.clubs import access_to_out
from services.club_service.schemas.announcements import (
    BookingDecisionNotice,
    EventPublishedNotice,
)
from services.club_service.schemas.clubs import ClubAccessOut
from services.club_service.schemas.users import InternalUserOut
from services.club_service.services.access import resolve_club_access
from services.club_service.services.notifications import (
    notify_booking_decision,
    notify_event_published,
)
from services.club_service.services.users import get_user
from shared.auth import require_service_key

router = APIRouter(
    prefix="/internal",
    tags=["internal (service-to-service)"],
    dependencies=[Depends(require_service_key)],
)


@router.get("/users/{user_id}", response_model=InternalUserOut)
def internal_get_user(user_id: int, db: Session = Depends(get_db)) -> InternalUserOut:
    """Return basic account information for another service."""
    return InternalUserOut.model_validate(get_user(db, user_id))


class UserLookup(BaseModel):
    """Ids of the users to look up (at most 500 per call)."""

    ids: list[int] = Field(max_length=500)


@router.post("/users/lookup", response_model=list[InternalUserOut])
def internal_lookup_users(data: UserLookup, db: Session = Depends(get_db)) -> list[InternalUserOut]:
    """Return basic info for many users at once (unknown ids are skipped)."""
    if not data.ids:
        return []
    users = db.scalars(select(User).where(User.id.in_(data.ids)).order_by(User.id)).all()
    return [InternalUserOut.model_validate(u) for u in users]


@router.get("/clubs/{club_id}/access/{user_id}", response_model=ClubAccessOut)
def internal_club_access(
    club_id: int, user_id: int, db: Session = Depends(get_db)
) -> ClubAccessOut:
    """Return a user's global and club role for a club (for background jobs)."""
    return access_to_out(resolve_club_access(db, get_user(db, user_id), club_id))


class NotifiedCount(BaseModel):
    """How many users were notified."""

    notified: int


@router.post("/clubs/{club_id}/event-published", response_model=NotifiedCount)
def internal_event_published(
    club_id: int, data: EventPublishedNotice, db: Session = Depends(get_db)
) -> NotifiedCount:
    """The Event service reports a published event: notify the club's members and the
    students who favorited it (not the organiser who published it)."""
    return NotifiedCount(notified=notify_event_published(db, club_id, data))


@router.post("/clubs/{club_id}/booking-decision", response_model=NotifiedCount)
def internal_booking_decision(
    club_id: int, data: BookingDecisionNotice, db: Session = Depends(get_db)
) -> NotifiedCount:
    """The Resource service reports that an admin approved or rejected a venue/equipment
    request: notify the requester and the club's president and vice president."""
    return NotifiedCount(notified=notify_booking_decision(db, club_id, data))
