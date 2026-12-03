"""REST gateways from the Event service to other services.

* Club & Membership: is this user a President / Committee Leader of the club?
  (``shared.clients.ClubGateway``; forwards the user's own JWT)
* Resource & Equipment: book, list, cancel and reschedule an event's resources
  (internal endpoints, authenticated with ``X-Service-Key``)
* Registration & Ticketing: cancel an event's registrations and check that a
  capacity change still fits everyone registered (internal endpoints)

Routes receive gateways through FastAPI dependencies, so tests can swap in fakes.
"""

from datetime import datetime

from services.event_service.models import Event
from services.event_service.schemas.events import BookingInfo
from shared.clients import ClubGateway, get_club_gateway
from shared.config import API_PREFIX, get_settings
from shared.service_client import ServiceClient


class ResourceGateway:
    """Calls the Resource & Equipment service's internal booking endpoints."""

    def __init__(self, client: ServiceClient | None = None) -> None:
        """Use `client`, or one pointing at RESOURCE_SERVICE_URL."""
        self.client = client or ServiceClient(get_settings().resource_service_url, "Resource")

    def book(
        self,
        event: Event,
        resource_id: int,
        user_id: int,
        notes: str | None,
        *,
        quantity: int = 1,
        start: datetime | None = None,
        end: datetime | None = None,
        auto_approve: bool = False,
    ) -> BookingInfo:
        """Request `resource_id` for the event, for the slot `start`-`end` (setup to
        clean-up; default: the event's own time). Pending until an admin approves it,
        unless `auto_approve`. 409 if it's taken or not enough units are free."""
        data = self.client.post(
            f"{API_PREFIX}/internal/bookings",
            internal=True,
            json={
                "resource_id": resource_id,
                "event_id": event.id,
                "club_id": event.club_id,
                "booked_by_user_id": user_id,
                "start_time": (start or event.start_time).isoformat(),
                "end_time": (end or event.end_time).isoformat(),
                "quantity": quantity,
                "notes": notes,
                "auto_approve": auto_approve,
            },
        )
        return BookingInfo.model_validate(data)

    def list_for_club(self, club_id: int) -> list[BookingInfo]:
        """A club's bookings and requests that haven't ended yet."""
        data = self.client.get(f"{API_PREFIX}/internal/clubs/{club_id}/bookings", internal=True)
        return [BookingInfo.model_validate(item) for item in data]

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

    def reschedule(
        self,
        event_id: int,
        start: datetime,
        end: datetime,
        previous_start: datetime | None = None,
        previous_end: datetime | None = None,
    ) -> None:
        """Move an event's bookings with its new time (all or nothing, 409 on conflict).
        With the previous time, each booking keeps its setup and clean-up time."""
        body = {"start_time": start.isoformat(), "end_time": end.isoformat()}
        if previous_start and previous_end:
            body["previous_start_time"] = previous_start.isoformat()
            body["previous_end_time"] = previous_end.isoformat()
        self.client.post(
            f"{API_PREFIX}/internal/events/{event_id}/bookings/reschedule",
            internal=True,
            json=body,
        )


class RegistrationGateway:
    """Calls the Registration & Ticketing service's internal endpoints."""

    def __init__(self, client: ServiceClient | None = None) -> None:
        """Use `client`, or one pointing at REGISTRATION_SERVICE_URL."""
        self.client = client or ServiceClient(
            get_settings().registration_service_url, "Registration"
        )

    def cancel_all(self, event_id: int) -> int:
        """Cancel every registration of an event and invalidate the tickets."""
        data = self.client.post(
            f"{API_PREFIX}/internal/events/{event_id}/registrations/cancel", internal=True
        )
        return int(data["cancelled"])

    def is_registered(self, event_id: int, user_id: int) -> bool:
        """Whether the student has a confirmed registration for the event."""
        data = self.client.get(
            f"{API_PREFIX}/internal/events/{event_id}/registrations/{user_id}", internal=True
        )
        return bool(data["registered"])

    def set_capacity(self, event_id: int, capacity: int | None) -> None:
        """Set the event's seat limit in the Registration service (409 if more students
        are already registered than `capacity`; None means unlimited)."""
        self.client.request(
            "PUT",
            f"{API_PREFIX}/internal/events/{event_id}/capacity",
            internal=True,
            json={"capacity": capacity},
        )


def get_registration_gateway() -> RegistrationGateway:
    """FastAPI dependency providing the Registration gateway."""
    return RegistrationGateway()


def get_resource_gateway() -> ResourceGateway:
    """FastAPI dependency providing the Resource gateway."""
    return ResourceGateway()


__all__ = [
    "ClubGateway",
    "RegistrationGateway",
    "ResourceGateway",
    "get_club_gateway",
    "get_registration_gateway",
    "get_resource_gateway",
]
