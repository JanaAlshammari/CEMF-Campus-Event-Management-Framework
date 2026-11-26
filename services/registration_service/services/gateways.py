"""REST gateways from the Registration service to other services.

* Event Management: event details, capacity and status (forwards the user's JWT,
  so drafts stay invisible to students and they can't register for them).
* Club & Membership: organiser checks and attendee names (``shared.clients``).
"""

from services.registration_service.schemas.registrations import EventInfo
from shared.clients import ClubGateway, get_club_gateway
from shared.config import API_PREFIX, get_settings
from shared.service_client import ServiceClient


class EventGateway:
    """Calls the Event Management service."""

    def __init__(self, client: ServiceClient | None = None) -> None:
        """Use `client`, or one pointing at EVENT_SERVICE_URL."""
        self.client = client or ServiceClient(get_settings().event_service_url, "Event")

    def get_event(self, event_id: int, token: str) -> EventInfo:
        """Return event details as the user may see them (404 for drafts they can't see)."""
        return EventInfo.model_validate(
            self.client.get(f"{API_PREFIX}/events/{event_id}", token=token)
        )


def get_event_gateway() -> EventGateway:
    """FastAPI dependency providing the Event gateway."""
    return EventGateway()


__all__ = ["ClubGateway", "EventGateway", "get_club_gateway", "get_event_gateway"]
