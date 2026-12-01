"""REST gateways shared by several services.

* ``ClubGateway`` - Club & Membership: club-scoped permission checks, user names.
* ``EventGateway`` - Event Management: event details, capacity and status.

Services receive these through FastAPI dependencies, so tests can swap in fakes.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from shared.config import API_PREFIX, get_settings
from shared.schemas import ClubAccessInfo
from shared.service_client import ServiceClient


class UserInfo(BaseModel):
    """Basic account information returned by the Club service's internal lookup."""

    id: int
    email: str
    full_name: str
    university_id: str | None
    role: str
    is_active: bool


class ClubGateway:
    """Calls the Club & Membership service."""

    def __init__(self, client: ServiceClient | None = None) -> None:
        """Use `client`, or one pointing at CLUB_SERVICE_URL."""
        self.client = client or ServiceClient(get_settings().club_service_url, "Club & Membership")

    def get_access(self, club_id: int, token: str) -> ClubAccessInfo:
        """Return the user's global and club role for `club_id` (forwards the user's JWT).

        Raises 404 if the club doesn't exist and 401 if the account is deactivated.
        """
        data = self.client.get(f"{API_PREFIX}/clubs/{club_id}/access", token=token)
        return ClubAccessInfo.model_validate(data)

    def lookup_users(self, user_ids: list[int]) -> dict[int, UserInfo]:
        """Return basic info for many users in one internal call (unknown ids are skipped)."""
        if not user_ids:
            return {}
        data = self.client.post(
            f"{API_PREFIX}/internal/users/lookup",
            internal=True,
            json={"ids": sorted(set(user_ids))},
        )
        return {item["id"]: UserInfo.model_validate(item) for item in data}

    def notify_event_published(
        self,
        club_id: int,
        event_id: int,
        title: str,
        start_time: datetime,
        location: str,
        published_by_user_id: int | None,
    ) -> int:
        """Ask the Club service to notify the club's members and fans about a newly
        published event (internal call). Returns how many users were notified."""
        data = self.client.post(
            f"{API_PREFIX}/internal/clubs/{club_id}/event-published",
            internal=True,
            json={
                "event_id": event_id,
                "title": title[:200],
                "start_time": start_time.isoformat(),
                "location": location[:200],
                "published_by_user_id": published_by_user_id,
            },
        )
        return int(data["notified"])

    def notify_booking_decision(
        self,
        club_id: int,
        *,
        booking_id: int,
        approved: bool,
        resource_name: str,
        start_time: datetime,
        end_time: datetime,
        booked_by_user_id: int,
        note: str | None,
    ) -> int:
        """Ask the Club service to tell the requester, the president and the vice president
        that a venue/equipment request was approved or rejected (internal call).
        Returns how many users were notified."""
        data = self.client.post(
            f"{API_PREFIX}/internal/clubs/{club_id}/booking-decision",
            internal=True,
            json={
                "booking_id": booking_id,
                "approved": approved,
                "resource_name": resource_name[:150],
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "booked_by_user_id": booked_by_user_id,
                "note": note,
            },
        )
        return int(data["notified"])


def get_club_gateway() -> ClubGateway:
    """FastAPI dependency providing the Club gateway."""
    return ClubGateway()


class EventInfo(BaseModel):
    """The parts of an Event (Event Management service) other services rely on."""

    model_config = ConfigDict(extra="ignore")

    id: int
    club_id: int
    title: str
    location: str = ""
    status: str
    start_time: datetime
    end_time: datetime
    capacity: int


class EventGateway:
    """Calls the Event Management service."""

    def __init__(self, client: ServiceClient | None = None) -> None:
        """Use `client`, or one pointing at EVENT_SERVICE_URL."""
        self.client = client or ServiceClient(get_settings().event_service_url, "Event")

    def get_event(self, event_id: int, token: str) -> EventInfo:
        """Return event details as the user may see them (forwards the user's JWT, so
        drafts are 404 for students)."""
        return EventInfo.model_validate(
            self.client.get(f"{API_PREFIX}/events/{event_id}", token=token)
        )


def get_event_gateway() -> EventGateway:
    """FastAPI dependency providing the Event gateway."""
    return EventGateway()
