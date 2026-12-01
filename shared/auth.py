"""Authentication & RBAC dependencies used by every service.

Two kinds of role exist in CEMF:

* **Global role** (``student`` / ``admin``): stored on the user account and
  carried inside the JWT. Checked locally by any service with `require_roles`.
* **Club role** (``member`` / ``committee_leader`` / ``president``): stored on
  the user's membership of a specific club, owned by the Club & Membership
  service. It is *not* put in the JWT (it can change during the token's 8-hour
  lifetime). Other services resolve it live through
  ``GET /api/v1/clubs/{club_id}/access`` on the Club service.

Service-to-service endpoints are protected by `require_service_key`, which
checks the ``X-Service-Key`` header against ``INTERNAL_SERVICE_KEY``.
"""

import hmac
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shared.config import PLACEHOLDER_PREFIX, get_settings
from shared.errors import ForbiddenError, UnauthorizedError
from shared.security import decode_access_token

SERVICE_KEY_HEADER: str = "X-Service-Key"


class GlobalRole(StrEnum):
    """Account-level roles."""

    STUDENT = "student"
    ADMIN = "admin"


class ClubRole(StrEnum):
    """Club-scoped roles held through an accepted membership."""

    MEMBER = "member"
    COMMITTEE_LEADER = "committee_leader"
    VICE_PRESIDENT = "vice_president"
    PRESIDENT = "president"


# The president and the vice president run the club with the same permissions
# (only the president or an admin appoints or removes the vice president).
PRESIDENT_ROLES = frozenset({ClubRole.PRESIDENT, ClubRole.VICE_PRESIDENT})
# Everyone who organises the club's events and posts as the club.
ORGANISER_ROLES = PRESIDENT_ROLES | {ClubRole.COMMITTEE_LEADER}
# Display order: president, vice president, committee leaders, members.
CLUB_ROLE_ORDER = {
    ClubRole.PRESIDENT: 0,
    ClubRole.VICE_PRESIDENT: 1,
    ClubRole.COMMITTEE_LEADER: 2,
    ClubRole.MEMBER: 3,
}


@dataclass(frozen=True)
class CurrentUser:
    """The authenticated caller, built from a verified JWT."""

    id: int
    email: str
    role: GlobalRole
    token: str

    @property
    def is_admin(self) -> bool:
        """Return True for system administrators."""
        return self.role == GlobalRole.ADMIN


# auto_error=False so a missing header produces our own consistent 401 response.
_bearer_scheme = HTTPBearer(auto_error=False, description="JWT from POST /api/v1/auth/login")


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> CurrentUser:
    """Return the authenticated user from the ``Authorization: Bearer`` header (401 otherwise)."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Not authenticated")
    claims = decode_access_token(credentials.credentials)
    try:
        return CurrentUser(
            id=int(claims["sub"]),
            email=str(claims.get("email", "")),
            role=GlobalRole(claims["role"]),
            token=credentials.credentials,
        )
    except (ValueError, KeyError) as exc:
        raise UnauthorizedError("Invalid authentication token") from exc


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> CurrentUser | None:
    """Return the user if a valid token is supplied, or None for anonymous callers."""
    if credentials is None:
        return None
    return get_current_user(credentials)


def require_roles(*roles: GlobalRole) -> Callable[..., CurrentUser]:
    """Build a dependency that only lets users with one of `roles` through (403 otherwise)."""

    def _dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise ForbiddenError()
        return user

    return _dependency


require_admin = require_roles(GlobalRole.ADMIN)
require_student = require_roles(GlobalRole.STUDENT)


def require_service_key(
    x_service_key: str | None = Header(default=None, alias=SERVICE_KEY_HEADER),
) -> None:
    """Allow a request only if it carries the correct internal service key.

    The check is disabled (always 403) while the key is still a placeholder,
    so a forgotten configuration never leaves internal endpoints open.
    """
    expected = get_settings().internal_service_key
    if not expected or expected.startswith(PLACEHOLDER_PREFIX):
        raise ForbiddenError("Internal service key is not configured")
    if x_service_key is None or not hmac.compare_digest(x_service_key, expected):
        raise ForbiddenError("Invalid service key")
