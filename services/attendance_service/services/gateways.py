"""REST gateways used by the Attendance service.

* Event Management: event details (``shared.clients.EventGateway``).
* Club & Membership: organiser checks, student names (``shared.clients.ClubGateway``).
* Registration & Ticketing: validate a ticket and mark it checked in; seat counts.
"""

from services.attendance_service.schemas.attendance import Registrant, TicketCheck
from shared.clients import ClubGateway, EventGateway, get_club_gateway, get_event_gateway
from shared.config import API_PREFIX, get_settings
from shared.service_client import ServiceClient


class RegistrationGateway:
    """Calls the Registration & Ticketing service."""

    def __init__(self, client: ServiceClient | None = None) -> None:
        """Use `client`, or one pointing at REGISTRATION_SERVICE_URL."""
        self.client = client or ServiceClient(
            get_settings().registration_service_url, "Registration"
        )

    def check_in(self, ticket_code: str, event_id: int) -> TicketCheck:
        """Validate the ticket for this event and mark it checked in (exactly once)."""
        data = self.client.post(
            f"{API_PREFIX}/internal/tickets/check-in",
            internal=True,
            json={"ticket_code": ticket_code, "event_id": event_id},
        )
        return TicketCheck.model_validate(data)

    def registrants(self, event_id: int) -> list[Registrant]:
        """Confirmed registrations of the event with their ticket codes (internal)."""
        data = self.client.get(
            f"{API_PREFIX}/internal/events/{event_id}/registrants", internal=True
        )
        return [Registrant.model_validate(r) for r in data]

    def registered_count(self, event_id: int, token: str) -> int:
        """Number of confirmed registrations for the event."""
        data = self.client.get(f"{API_PREFIX}/events/{event_id}/seats", token=token)
        return int(data["registered"])


def get_registration_gateway() -> RegistrationGateway:
    """FastAPI dependency providing the Registration gateway."""
    return RegistrationGateway()


__all__ = [
    "ClubGateway",
    "EventGateway",
    "RegistrationGateway",
    "get_club_gateway",
    "get_event_gateway",
    "get_registration_gateway",
]
