"""Resource endpoints: browse, availability (logged in) and management (admin)."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from services.resource_service.database import get_db
from services.resource_service.models import ResourceType
from services.resource_service.schemas.resources import (
    AvailabilityOut,
    ResourceCreate,
    ResourceOut,
    ResourceUpdate,
)
from services.resource_service.services import resources as resource_service
from shared.auth import CurrentUser, get_current_user, require_admin
from shared.errors import BadRequestError
from shared.schemas import Page

router = APIRouter(prefix="/resources", tags=["resources"])


def validate_window(start: datetime | None, end: datetime | None) -> None:
    """Both or neither bound must be given, with timezones, and end after start."""
    if (start is None) != (end is None):
        raise BadRequestError("Provide both start and end of the time window")
    if start is None or end is None:
        return
    if start.tzinfo is None or end.tzinfo is None:
        raise BadRequestError("Times must include a timezone, e.g. 2026-12-01T10:00:00Z")
    if end <= start:
        raise BadRequestError("The end of the time window must be after its start")


@router.get("", response_model=Page[ResourceOut])
def list_resources(
    q: str | None = Query(default=None, max_length=100, description="Name, location, description"),
    resource_type: ResourceType | None = None,
    min_capacity: int | None = Query(default=None, ge=1),
    available_from: datetime | None = Query(default=None, description="ISO time with timezone"),
    available_to: datetime | None = Query(default=None, description="ISO time with timezone"),
    include_inactive: bool = Query(default=False, description="Admins only"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[ResourceOut]:
    """Search resources. Pass `available_from` + `available_to` to list only free ones."""
    validate_window(available_from, available_to)
    items, total = resource_service.list_resources(
        db,
        q=q,
        resource_type=resource_type,
        min_capacity=min_capacity,
        available_from=available_from,
        available_to=available_to,
        include_inactive=include_inactive and user.is_admin,
        limit=limit,
        offset=offset,
    )
    return Page[ResourceOut](
        items=[ResourceOut.model_validate(r) for r in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ResourceOut, status_code=status.HTTP_201_CREATED)
def create_resource(
    data: ResourceCreate,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ResourceOut:
    """**Admin:** add a bookable resource."""
    return ResourceOut.model_validate(resource_service.create_resource(db, data))


@router.get("/{resource_id}", response_model=ResourceOut)
def get_resource(
    resource_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResourceOut:
    """View a resource (inactive resources: admins only)."""
    resource = resource_service.get_resource(db, resource_id, include_inactive=user.is_admin)
    return ResourceOut.model_validate(resource)


@router.patch("/{resource_id}", response_model=ResourceOut)
def update_resource(
    resource_id: int,
    data: ResourceUpdate,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ResourceOut:
    """**Admin:** edit a resource (also used to re-activate it)."""
    return ResourceOut.model_validate(resource_service.update_resource(db, resource_id, data))


@router.delete("/{resource_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_resource(
    resource_id: int,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    """**Admin:** remove (deactivate) a resource. `409` while it has upcoming bookings."""
    resource_service.deactivate_resource(db, resource_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{resource_id}/availability", response_model=AvailabilityOut)
def get_availability(
    resource_id: int,
    start_time: datetime = Query(description="ISO time with timezone"),
    end_time: datetime = Query(description="ISO time with timezone"),
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AvailabilityOut:
    """Show whether a resource is free in a window, and which periods are already booked."""
    validate_window(start_time, end_time)
    return resource_service.availability(db, resource_id, start_time, end_time)
