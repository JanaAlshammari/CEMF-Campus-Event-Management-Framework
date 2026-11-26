"""Internal endpoints for other services (``X-Service-Key`` required)."""

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.attendance_service.database import get_db
from services.attendance_service.models import Attendance
from shared.auth import require_service_key

router = APIRouter(
    prefix="/internal",
    tags=["internal (service-to-service)"],
    dependencies=[Depends(require_service_key)],
)


class AttendanceCheckOut(BaseModel):
    """Whether a student checked in at an event."""

    event_id: int
    user_id: int
    attended: bool
    checked_in_at: datetime | None


@router.get("/events/{event_id}/attendance/{user_id}", response_model=AttendanceCheckOut)
def attendance_check(
    event_id: int, user_id: int, db: Session = Depends(get_db)
) -> AttendanceCheckOut:
    """Used by the Feedback service: only attendees may give feedback."""
    checked_in_at = db.scalar(
        select(Attendance.checked_in_at).where(
            Attendance.event_id == event_id, Attendance.user_id == user_id
        )
    )
    return AttendanceCheckOut(
        event_id=event_id,
        user_id=user_id,
        attended=checked_in_at is not None,
        checked_in_at=checked_in_at,
    )
