"""Internal service-to-service endpoints.

These are **not** for browsers. Every route requires the ``X-Service-Key``
header (``INTERNAL_SERVICE_KEY``); without a correct key the response is 403.
They are read-only and expose only what other services need, e.g. the
student's name for a certificate generated in the background (when no user
token is available to forward).
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.routes.clubs import access_to_out
from services.club_service.schemas.clubs import ClubAccessOut
from services.club_service.schemas.users import InternalUserOut
from services.club_service.services.access import resolve_club_access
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


@router.get("/clubs/{club_id}/access/{user_id}", response_model=ClubAccessOut)
def internal_club_access(
    club_id: int, user_id: int, db: Session = Depends(get_db)
) -> ClubAccessOut:
    """Return a user's global and club role for a club (for background jobs)."""
    return access_to_out(resolve_club_access(db, get_user(db, user_id), club_id))
