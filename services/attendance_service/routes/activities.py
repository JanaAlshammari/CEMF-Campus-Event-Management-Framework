"""Internal club and committee activities (credited as volunteer hours)."""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from services.attendance_service.database import get_db
from services.attendance_service.schemas.attendance import ActivityCreate, ActivityOut
from services.attendance_service.services import activities as activity_service
from services.attendance_service.services.gateways import ClubGateway, get_club_gateway
from shared.auth import CurrentUser, get_current_user

router = APIRouter(prefix="/clubs/{club_id}/activities", tags=["club activities"])


@router.get("", response_model=list[ActivityOut])
def list_activities(
    club_id: int,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> list[ActivityOut]:
    """**President / vice president / committee leaders:** the club's internal activities
    (committee meetings, internal workshops, club tasks) with the hours credited."""
    return activity_service.list_activities(db, club_gw, user, club_id)


@router.post("", response_model=ActivityOut, status_code=status.HTTP_201_CREATED)
def create_activity(
    club_id: int,
    data: ActivityCreate,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> ActivityOut:
    """**President / vice president** (any activity) or **committee leader** (their own
    committees, `committee_id` required): record an activity that has taken place and
    credit `hours` to each participant (accepted club members). The hours count toward
    their volunteer hours. `400 activity_in_future`, `403 not_your_committee`,
    `400 not_club_member`."""
    return activity_service.create_activity(db, club_gw, user, club_id, data)


@router.delete("/{activity_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_activity(
    club_id: int,
    activity_id: int,
    user: CurrentUser = Depends(get_current_user),
    club_gw: ClubGateway = Depends(get_club_gateway),
    db: Session = Depends(get_db),
) -> Response:
    """**President / vice president or the author:** delete an activity recorded by
    mistake (its credited hours are removed)."""
    activity_service.delete_activity(db, club_gw, user, club_id, activity_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
