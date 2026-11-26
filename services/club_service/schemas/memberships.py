"""Membership application and member-management schemas."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from services.club_service.models.enums import ClubRole, MembershipStatus
from services.club_service.schemas.common import ORMModel
from services.club_service.schemas.users import UserBrief, UserOut


class ApplicationCreate(BaseModel):
    """A student applies to join a club."""

    motivation: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = (
        None
    )


class ApplicationDecision(BaseModel):
    """President/admin decision on a pending application."""

    decision: Literal["accepted", "rejected"]


class MemberRoleUpdate(BaseModel):
    """President assigns or removes the Committee Leader role."""

    club_role: Literal["member", "committee_leader"]


class MembershipOut(ORMModel):
    """A membership / application record."""

    id: int
    club_id: int
    club_name: str
    user: UserBrief
    status: MembershipStatus
    club_role: ClubRole
    motivation: str | None
    created_at: datetime
    decided_at: datetime | None


class MeOut(UserOut):
    """The current user plus all of their club applications/memberships."""

    memberships: list[MembershipOut]
