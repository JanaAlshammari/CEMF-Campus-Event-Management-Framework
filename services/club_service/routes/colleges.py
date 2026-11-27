"""College endpoints: the tabs on the Clubs page (admins manage the list)."""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_admin, get_active_user
from services.club_service.models import User
from services.club_service.schemas.colleges import CollegeCreate, CollegeOut, CollegeUpdate
from services.club_service.services import colleges as college_service

router = APIRouter(prefix="/colleges", tags=["colleges"])


@router.get("", response_model=list[CollegeOut])
def list_colleges(
    _: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> list[CollegeOut]:
    """All colleges in tab order, with the number of active clubs in each."""
    return college_service.list_colleges(db)


@router.post("", response_model=CollegeOut, status_code=status.HTTP_201_CREATED)
def create_college(
    data: CollegeCreate, _: User = Depends(get_active_admin), db: Session = Depends(get_db)
) -> CollegeOut:
    """**Admin:** add a college."""
    return CollegeOut.model_validate(college_service.create_college(db, data))


@router.patch("/{college_id}", response_model=CollegeOut)
def update_college(
    college_id: int,
    data: CollegeUpdate,
    _: User = Depends(get_active_admin),
    db: Session = Depends(get_db),
) -> CollegeOut:
    """**Admin:** rename or reorder a college."""
    college = college_service.update_college(db, college_id, data)
    counts = {c.id: c.club_count for c in college_service.list_colleges(db)}
    return CollegeOut.model_validate(college).model_copy(
        update={"club_count": counts.get(college.id, 0)}
    )


@router.delete("/{college_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_college(
    college_id: int, _: User = Depends(get_active_admin), db: Session = Depends(get_db)
) -> Response:
    """**Admin:** remove a college that has no clubs (`409 college_has_clubs` otherwise)."""
    college_service.delete_college(db, college_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
