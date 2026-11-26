"""REST gateways to the Club & Membership service, shared by every service that needs
club-scoped permission checks or user names.

Services receive these through FastAPI dependencies, so tests can swap in fakes.
"""

from pydantic import BaseModel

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


def get_club_gateway() -> ClubGateway:
    """FastAPI dependency providing the Club gateway."""
    return ClubGateway()
