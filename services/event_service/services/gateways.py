"""REST gateways from the Event service to other services.

* Club & Membership: is this user a President / Committee Leader of the club?
  (forwards the user's own JWT, so the Club service applies its own checks)
* Resource & Equipment: book, list, cancel and reschedule an event's resources
  (internal endpoints, authenticated with ``X-Service-Key``)

Routes receive gateways through FastAPI dependencies, so tests can swap in fakes.
"""

from datetime import datetime

from services.event_service.models import Event
from services.event_service.schemas.events import BookingInfo
from shared.config import API_PREFIX, get_settings
from shared.schemas import ClubAccessInfo
from shared.service_client import ServiceClient


class ClubGateway:
    """Calls the Club & Membership service."""

    def __init__(self, client: ServiceClient | None = None) -> None:
        """Use `client`, or one pointing at CLUB_SERVICE_URL."""
        self.client = client or ServiceClient(get_settings().club_service_url, "Club & Membership")

    def get_access(self, club_id: int, token: str) -> ClubAccessInfo:
        """Return the user's global and club role for `club_id` (404 if the club doesn't exist)."""
        data = self.client.get(f"{API_PREFIX}/clubs/{club_id}/access", token=token)
        return ClubAccessInfo.model_validate(data)


class ResourceGateway:
    """Calls the Resource & Equipment service's internal booking endpoints."""

    def __init__(self, client: ServiceClient | None = None) -> None:
        """Use `client`, or one pointing at RESOURCE_SERVICE_URL."""
        self.client = client or ServiceClient(get_settings().resource_service_url, "Resource")

    def book(self, event: Event, resource_id: int, user_id: int, notes: str | None) -> BookingInfo:
        """Book `resource_id` for the event's time window (409 if it's taken)."""
        data = self.client.post(
            f"{API_PREFIX}/internal/bookings",
            internal=True,
            json={
                "resource_id": resource_id,
                "event_id": event.id,
                "club_id": event.club_id,
                "booked_by_user_id": user_id,
                "start_time": event.start_time.isoformat(),
                "end_time": event.end_time.isoformat(),
                "notes": notes,
            },
        )
        return BookingInfo.model_validate(data)

    def list_for_event(self, event_id: int) -> list[BookingInfo]:
        """All bookings (confirmed and cancelled) of an event."""
        data = self.client.get(f"{API_PREFIX}/internal/events/{event_id}/bookings", internal=True)
        return [BookingInfo.model_validate(item) for item in data]

    def cancel(self, event_id: int, booking_id: int) -> BookingInfo:
        """Cancel one booking of an event."""
        data = self.client.post(
            f"{API_PREFIX}/internal/events/{event_id}/bookings/{booking_id}/cancel", internal=True
        )
        return BookingInfo.model_validate(data)

    def cancel_all(self, event_id: int) -> int:
        """Release every resource booked for an event. Returns how many were cancelled."""
        data = self.client.post(
            f"{API_PREFIX}/internal/events/{event_id}/bookings/cancel", internal=True
        )
        return int(data["cancelled"])

    def reschedule(self, event_id: int, start: datetime, end: datetime) -> None:
        """Move all of an event's bookings to a new window (all or nothing, 409 on conflict)."""
        self.client.post(
            f"{API_PREFIX}/internal/events/{event_id}/bookings/reschedule",
            internal=True,
            json={"start_time": start.isoformat(), "end_time": end.isoformat()},
        )


def get_club_gateway() -> ClubGateway:
    """FastAPI dependency providing the Club gateway."""
    return ClubGateway()


def get_resource_gateway() -> ResourceGateway:
    """FastAPI dependency providing the Resource gateway."""
    return ResourceGateway()
