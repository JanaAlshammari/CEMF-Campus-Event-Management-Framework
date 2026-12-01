"""Resource management and availability queries.

Bookings are time slots, not whole days: a room booked 09:00-11:00 is free again at
11:00 for the next event. A venue is free in a window when no approved booking
overlaps it. Equipment has a quantity: the units free in a window are the quantity
minus the most units in use *at the same moment* during that window (two bookings
that don't overlap each other don't add up).
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.resource_service.models import (
    ACTIVE_STATUSES,
    BookingStatus,
    Resource,
    ResourceBooking,
    ResourceType,
)
from services.resource_service.schemas.resources import (
    VENUE_QUANTITY,
    AvailabilityOut,
    BusySlot,
    ResourceCreate,
    ResourceOut,
    ResourceUpdate,
    ScheduleItem,
)
from shared.database import utcnow
from shared.errors import BadRequestError, ConflictError, NotFoundError
from shared.query import like_pattern

_DUPLICATE_NAME = "A resource with this name already exists"


def overlaps(
    start: datetime, end: datetime, statuses: Iterable[BookingStatus] = (BookingStatus.CONFIRMED,)
):
    """SQL condition: a booking with one of `statuses` overlapping [start, end)."""
    return and_(
        ResourceBooking.status.in_(list(statuses)),
        ResourceBooking.start_time < end,
        ResourceBooking.end_time > start,
    )


def peak_usage(bookings: Iterable[ResourceBooking], start: datetime, end: datetime) -> int:
    """The most units used at the same moment within [start, end)."""
    points: list[tuple[datetime, int, int]] = []
    for b in bookings:
        s, e = max(b.start_time, start), min(b.end_time, end)
        if s < e:
            points.append((s, 1, b.quantity))
            points.append((e, 0, -b.quantity))  # at the same instant, ends come first
    points.sort(key=lambda p: (p[0], p[1]))
    current = peak = 0
    for _, _, delta in points:
        current += delta
        peak = max(peak, current)
    return peak


def approved_bookings(
    db: Session,
    resource_ids: Iterable[int],
    start: datetime,
    end: datetime,
    *,
    ignore_event_id: int | None = None,
    ignore_booking_id: int | None = None,
) -> dict[int, list[ResourceBooking]]:
    """Approved bookings overlapping [start, end), by resource."""
    ids = list(resource_ids)
    if not ids:
        return {}
    query = select(ResourceBooking).where(
        ResourceBooking.resource_id.in_(ids), overlaps(start, end)
    )
    if ignore_event_id is not None:
        query = query.where(ResourceBooking.event_id != ignore_event_id)
    if ignore_booking_id is not None:
        query = query.where(ResourceBooking.id != ignore_booking_id)
    out: dict[int, list[ResourceBooking]] = defaultdict(list)
    for b in db.scalars(query.order_by(ResourceBooking.start_time)):
        out[b.resource_id].append(b)
    return out


def free_units(resource: Resource, bookings: Iterable[ResourceBooking], start, end) -> int:
    """Units of `resource` free for the whole window, given its approved bookings."""
    return max(0, resource.quantity - peak_usage(bookings, start, end))


def to_resource_out(resource: Resource, available: int | None = None) -> ResourceOut:
    """Response schema; `available` is the free quantity in a requested window."""
    return ResourceOut.model_validate(resource).model_copy(update={"available_quantity": available})


def get_resource(db: Session, resource_id: int, include_inactive: bool = True) -> Resource:
    """Return a resource or raise 404."""
    resource = db.get(Resource, resource_id)
    if resource is None or (not include_inactive and not resource.is_active):
        raise NotFoundError("Resource not found")
    return resource


def _filtered(
    q: str | None, resource_type: ResourceType | None, venues: bool | None, include_inactive: bool
):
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
    if venues is True:
        query = query.where(Resource.resource_type != ResourceType.EQUIPMENT)
    elif venues is False:
        query = query.where(Resource.resource_type == ResourceType.EQUIPMENT)
    return query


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
    venues: bool | None = None,
    quantity: int = 1,
) -> tuple[list[ResourceOut], int]:
    """Search resources. With a time window, return only resources with at least
    `quantity` units free for the whole window (and how many are free)."""
    query = _filtered(q, resource_type, venues, include_inactive)
    if min_capacity is not None:
        query = query.where(Resource.capacity >= min_capacity)
    query = query.order_by(Resource.name)
    if available_from is None or available_to is None:
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        items = db.scalars(query.limit(limit).offset(offset)).all()
        return [to_resource_out(r) for r in items], total
    resources = list(db.scalars(query))
    booked = approved_bookings(db, (r.id for r in resources), available_from, available_to)
    free = [
        to_resource_out(r, units)
        for r in resources
        if (units := free_units(r, booked.get(r.id, []), available_from, available_to)) >= quantity
    ]
    return free[offset : offset + limit], len(free)


def create_resource(db: Session, data: ResourceCreate) -> Resource:
    """Admin adds a resource (names are unique, case-insensitive)."""
    _ensure_name_free(db, data.name)
    resource = Resource(**data.model_dump(), is_active=True)
    db.add(resource)
    _commit_or_conflict(db)
    db.refresh(resource)
    return resource


def _upcoming_peak(db: Session, resource_id: int) -> int:
    """The most units of a resource approved at the same moment from now on."""
    now = utcnow()
    rows = db.scalars(
        select(ResourceBooking).where(
            ResourceBooking.resource_id == resource_id,
            ResourceBooking.status == BookingStatus.CONFIRMED,
            ResourceBooking.end_time > now,
        )
    ).all()
    if not rows:
        return 0
    return peak_usage(rows, now, max(b.end_time for b in rows))


def update_resource(db: Session, resource_id: int, data: ResourceUpdate) -> Resource:
    """Admin edits a resource. Setting `capacity` to null clears it.

    Venues keep a quantity of 1; equipment can't go below the units already approved
    for one moment of an upcoming booking (409).
    """
    resource = get_resource(db, resource_id)
    if data.name is not None and data.name.lower() != resource.name.lower():
        _ensure_name_free(db, data.name)
    new_type = data.resource_type or resource.resource_type
    new_quantity = data.quantity if data.quantity is not None else resource.quantity
    if new_type != ResourceType.EQUIPMENT and new_quantity != 1:
        raise BadRequestError(VENUE_QUANTITY)
    if new_quantity < resource.quantity:
        in_use = _upcoming_peak(db, resource.id)
        if new_quantity < in_use:
            raise ConflictError(
                f"{in_use} units of {resource.name} are already approved for the same time "
                "on an upcoming booking",
                reason="quantity_in_use",
            )
    for field in data.model_fields_set:
        value = getattr(data, field)
        if value is None and field != "capacity":
            continue
        setattr(resource, field, value)
    _commit_or_conflict(db)
    db.refresh(resource)
    return resource


def deactivate_resource(db: Session, resource_id: int) -> None:
    """Admin removes a resource. Refused (409) while it has upcoming approved or pending
    bookings."""
    resource = get_resource(db, resource_id)
    upcoming = db.scalar(
        select(func.count())
        .select_from(ResourceBooking)
        .where(
            ResourceBooking.resource_id == resource.id,
            ResourceBooking.status.in_(ACTIVE_STATUSES),
            ResourceBooking.end_time > utcnow(),
        )
    )
    if upcoming:
        raise ConflictError(
            f"This resource has {upcoming} upcoming booking(s) or request(s). Cancel or "
            "reject them before removing it."
        )
    resource.is_active = False
    db.commit()


def _slot(b: ResourceBooking) -> BusySlot:
    return BusySlot(
        start_time=b.start_time,
        end_time=b.end_time,
        quantity=b.quantity,
        status=b.status,
        club_id=b.club_id,
        event_id=b.event_id,
    )


def availability(
    db: Session, resource_id: int, start: datetime, end: datetime, quantity: int = 1
) -> AvailabilityOut:
    """Approved bookings and pending requests of a resource that overlap [start, end)."""
    resource = get_resource(db, resource_id)
    rows = db.scalars(
        select(ResourceBooking)
        .where(ResourceBooking.resource_id == resource_id, overlaps(start, end, ACTIVE_STATUSES))
        .order_by(ResourceBooking.start_time)
    ).all()
    approved = [b for b in rows if b.status == BookingStatus.CONFIRMED]
    units = free_units(resource, approved, start, end) if resource.is_active else 0
    return AvailabilityOut(
        resource_id=resource_id,
        start_time=start,
        end_time=end,
        total_quantity=resource.quantity,
        available_quantity=units,
        is_available=units >= quantity,
        busy=[_slot(b) for b in approved],
        pending=[_slot(b) for b in rows if b.status == BookingStatus.PENDING],
    )


def schedule(
    db: Session, start: datetime, end: datetime, venues: bool | None = None
) -> list[ScheduleItem]:
    """Every active resource with its approved and pending bookings in [start, end):
    venues first (by name), then equipment."""
    resources = list(db.scalars(_filtered(None, None, venues, False).order_by(Resource.name)))
    rows = db.scalars(
        select(ResourceBooking)
        .where(
            ResourceBooking.resource_id.in_([r.id for r in resources]),
            overlaps(start, end, ACTIVE_STATUSES),
        )
        .order_by(ResourceBooking.start_time)
    ).all()
    by_resource: dict[int, list[ResourceBooking]] = defaultdict(list)
    for b in rows:
        by_resource[b.resource_id].append(b)
    items = []
    for r in sorted(resources, key=lambda r: (not r.is_venue, r.name.lower())):
        mine = by_resource.get(r.id, [])
        approved = [b for b in mine if b.status == BookingStatus.CONFIRMED]
        units = free_units(r, approved, start, end)
        items.append(
            ScheduleItem(
                resource=to_resource_out(r, units),
                available_quantity=units,
                slots=[_slot(b) for b in mine],
            )
        )
    return items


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
