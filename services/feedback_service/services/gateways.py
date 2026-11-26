"""REST gateways used by the Feedback service.

* Event Management: event details (``shared.clients.EventGateway``).
* Club & Membership: organiser checks, club names (``shared.clients.ClubGateway``).
* Attendance & Certification: did the student attend? how many attended?
"""

from services.feedback_service.schemas.surveys import AttendanceCheck
from shared.clients import ClubGateway, EventGateway, get_club_gateway, get_event_gateway
from shared.config import API_PREFIX, get_settings
from shared.service_client import ServiceClient


class AttendanceGateway:
    """Calls the Attendance & Certification service."""

    def __init__(self, client: ServiceClient | None = None) -> None:
        """Use `client`, or one pointing at ATTENDANCE_SERVICE_URL."""
        self.client = client or ServiceClient(get_settings().attendance_service_url, "Attendance")

    def attended(self, event_id: int, user_id: int) -> bool:
        """True if the student checked in at the event (internal endpoint)."""
        data = self.client.get(
            f"{API_PREFIX}/internal/events/{event_id}/attendance/{user_id}", internal=True
        )
        return AttendanceCheck.model_validate(data).attended

    def attendee_count(self, event_id: int, token: str) -> int:
        """Number of students checked in (organiser's token)."""
        data = self.client.get(f"{API_PREFIX}/events/{event_id}/check-ins/summary", token=token)
        return int(data["checked_in"])


def get_attendance_gateway() -> AttendanceGateway:
    """FastAPI dependency providing the Attendance gateway."""
    return AttendanceGateway()


__all__ = [
    "AttendanceGateway",
    "ClubGateway",
    "EventGateway",
    "get_attendance_gateway",
    "get_club_gateway",
    "get_event_gateway",
]
