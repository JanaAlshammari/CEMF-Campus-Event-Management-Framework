"""Club-scoped RBAC: combines the global role with the user's role in a specific club.

Permission matrix (for one club):

=====================  ======  ======================  ================  =====
Permission             Admin   President / Vice Pres.  Committee Leader  Member
=====================  ======  ======================  ================  =====
manage events          yes     yes                     yes               no
review applications    yes     yes                     yes               no
manage club / members  yes     yes                     no                no
=====================  ======  ======================  ================  =====

The vice president shares the president's permissions; only the president or an
admin appoints or removes the vice president.
"""

from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.club_service.models import Club, ClubRole, GlobalRole, Membership, MembershipStatus
from services.club_service.models import User
from shared.auth import ORGANISER_ROLES, PRESIDENT_ROLES
from shared.errors import ForbiddenError, NotFoundError


class ClubPermission(StrEnum):
    """Actions that require a club-scoped role."""

    MANAGE_EVENTS = "manage_events"
    REVIEW_APPLICATIONS = "review_applications"
    MANAGE_CLUB = "manage_club"


@dataclass(frozen=True)
class ClubAccess:
    """Resolved access of one user to one club."""

    club_id: int
    club_name: str
    user_id: int
    global_role: GlobalRole
    club_is_active: bool
    membership_status: MembershipStatus | None
    club_role: ClubRole | None

    @property
    def is_admin(self) -> bool:
        """Return True for system administrators."""
        return self.global_role == GlobalRole.ADMIN

    @property
    def can_manage_events(self) -> bool:
        """Admins, presidents, vice presidents and committee leaders organise events."""
        return self.is_admin or self.club_role in ORGANISER_ROLES

    @property
    def can_review_applications(self) -> bool:
        """Admins, presidents and committee leaders accept or reject applicants."""
        return self.can_manage_events

    @property
    def can_manage_club(self) -> bool:
        """Admins, presidents and vice presidents edit the club and manage members."""
        return self.is_admin or self.club_role in PRESIDENT_ROLES

    @property
    def is_president(self) -> bool:
        """The club's president (not the vice president)."""
        return self.club_role == ClubRole.PRESIDENT

    def allows(self, permission: ClubPermission) -> bool:
        """Return True if this access level grants `permission`."""
        if permission == ClubPermission.MANAGE_EVENTS:
            return self.can_manage_events
        if permission == ClubPermission.REVIEW_APPLICATIONS:
            return self.can_review_applications
        return self.can_manage_club


def get_club_or_404(db: Session, club_id: int) -> Club:
    """Return a club or raise 404."""
    club = db.get(Club, club_id)
    if club is None:
        raise NotFoundError("Club not found")
    return club


def resolve_club_access(db: Session, user: User, club_id: int) -> ClubAccess:
    """Work out both role levels of `user` in club `club_id` (404 if the club doesn't exist)."""
    club = get_club_or_404(db, club_id)
    membership = db.scalar(
        select(Membership)
        .where(Membership.user_id == user.id, Membership.club_id == club_id)
        .where(Membership.status.in_([MembershipStatus.PENDING, MembershipStatus.ACCEPTED]))
    )
    status = membership.status if membership else None
    club_role = (
        membership.club_role
        if membership is not None and membership.status == MembershipStatus.ACCEPTED
        else None
    )
    return ClubAccess(
        club_id=club_id,
        club_name=club.name,
        user_id=user.id,
        global_role=user.role,
        club_is_active=club.is_active,
        membership_status=status,
        club_role=club_role,
    )


def require_club_permission(
    db: Session, user: User, club_id: int, permission: ClubPermission
) -> ClubAccess:
    """Return the user's club access, or raise 403 if it lacks `permission`."""
    access = resolve_club_access(db, user, club_id)
    if not access.allows(permission):
        raise ForbiddenError()
    return access
