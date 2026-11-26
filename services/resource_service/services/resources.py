"""Resource management and availability queries."""

from datetime import datetime

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.resource_service.models import BookingStatus, Resource, ResourceBooking, ResourceType
from services.resource_service.schemas.resources import (
    AvailabilityOut,
    BusySlot,
    ResourceCreate,
    ResourceUpdate,
)
from shared.database import utcnow
from shared.errors import ConflictError, NotFoundError
from shared.query import like_pattern

_DUPLICATE_NAME = "A resource with this name already exists"


def overlaps(start: datetime, end: datetime):
    """SQL condition: a confirmed booking overlapping [start, end)."""
    return and_(
        ResourceBooking.status == BookingStatus.CONFIRMED,
        ResourceBooking.start_time < end,
        ResourceBooking.end_time > start,
    )


def get_resource(db: Session, resource_id: int, include_inactive: bool = True) -> Resource:
    """Return a resource or raise 404."""
    resource = db.get(Resource, resource_id)
    if resource is None or (not include_inactive and not resource.is_active):
        raise NotFoundError("Resource not found")
    return resource


def list_resources(
    db: Session,
    *,
    q: str | None,
    resource_type: ResourceType | None,
    min_capacity: int | None,
    available_from: datetime | None,
    available_to: datetime | None,
    include_inactive: bool,
    limit: int,
    offset: int,
) -> tuple[list[Resource], int]:
    """Search resources; with a time window, return only resources free for the whole window."""
    query = select(Resource)
    if not include_inactive:
        query = query.where(Resource.is_active.is_(True))
    if q:
        pattern = like_pattern(q)
        query = query.where(
            or_(
                Resource.name.ilike(pattern, escape="\\"),
                Resource.location.ilike(pattern, escape="\\"),
                Resource.description.ilike(pattern, escape="\\"),
            )
        )
    if resource_type is not None:
        query = query.where(Resource.resource_type == resource_type)
    if min_capacity is not None:
        query = query.where(Resource.capacity >= min_capacity)
    if available_from is not None and available_to is not None:
        busy = exists().where(
            ResourceBooking.resource_id == Resource.id, overlaps(available_from, available_to)
        )
        query = query.where(~busy)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(query.order_by(Resource.name).limit(limit).offset(offset)).all()
    return list(items), total


def create_resource(db: Session, data: ResourceCreate) -> Resource:
    """Admin adds a resource (names are unique, case-insensitive)."""
    _ensure_name_free(db, data.name)
    resource = Resource(**data.model_dump(), is_active=True)
    db.add(resource)
    _commit_or_conflict(db)
    db.refresh(resource)
    return resource


def update_resource(db: Session, resource_id: int, data: ResourceUpdate) -> Resource:
    """Admin edits a resource. Setting `capacity` to null clears it."""
    resource = get_resource(db, resource_id)
    if data.name is not None and data.name.lower() != resource.name.lower():
        _ensure_name_free(db, data.name)
    for field in data.model_fields_set:
        value = getattr(data, field)
        if value is None and field != "capacity":
            continue
        setattr(resource, field, value)
    _commit_or_conflict(db)
    db.refresh(resource)
    return resource


def deactivate_resource(db: Session, resource_id: int) -> None:
    """Admin removes a resource. Refused (409) while it has upcoming confirmed bookings."""
    resource = get_resource(db, resource_id)
    upcoming = db.scalar(
        select(func.count())
        .select_from(ResourceBooking)
        .where(
            ResourceBooking.resource_id == resource.id,
            ResourceBooking.status == BookingStatus.CONFIRMED,
            ResourceBooking.end_time > utcnow(),
        )
    )
    if upcoming:
        raise ConflictError(
            f"This resource has {upcoming} upcoming booking(s). Cancel them before removing it."
        )
    resource.is_active = False
    db.commit()


def availability(db: Session, resource_id: int, start: datetime, end: datetime) -> AvailabilityOut:
    """List confirmed bookings of a resource that overlap [start, end)."""
    get_resource(db, resource_id)
    rows = db.scalars(
        select(ResourceBooking)
        .where(ResourceBooking.resource_id == resource_id, overlaps(start, end))
        .order_by(ResourceBooking.start_time)
    ).all()
    busy = [BusySlot(start_time=b.start_time, end_time=b.end_time) for b in rows]
    return AvailabilityOut(
        resource_id=resource_id,
        start_time=start,
        end_time=end,
        is_available=not busy,
        busy=busy,
    )


def _ensure_name_free(db: Session, name: str) -> None:
    """Raise 409 if another resource uses this name."""
    if db.scalar(select(Resource.id).where(func.lower(Resource.name) == name.lower())):
        raise ConflictError(_DUPLICATE_NAME)


def _commit_or_conflict(db: Session) -> None:
    """Commit, turning a unique-name race into 409."""
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(_DUPLICATE_NAME) from exc
