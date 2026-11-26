"""Club and club-access schemas."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from services.club_service.models.enums import ClubRole, GlobalRole, MembershipStatus
from services.club_service.schemas.users import UserBrief

ClubName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]


class ClubCreate(BaseModel):
    """Admin creates a club, optionally naming its president straight away."""

    name: ClubName
    description: LongText = ""
    activities: LongText = ""
    president_user_id: int | None = None


class ClubUpdate(BaseModel):
    """Club profile update. `is_active` may only be changed by an admin."""

    name: ClubName | None = None
    description: LongText | None = None
    activities: LongText | None = None
    is_active: bool | None = None


class ClubOut(BaseModel):
    """Club profile as shown to users."""

    id: int
    name: str
    description: str
    activities: str
    logo_url: str | None = Field(description="Relative URL of the logo image, if any")
    is_active: bool
    member_count: int
    president: UserBrief | None
    created_at: datetime


class PresidentAssign(BaseModel):
    """Admin assigns a club president."""

    user_id: int


class ClubAccessOut(BaseModel):
    """Both role levels for one user in one club, used by RBAC checks in every service."""

    club_id: int
    user_id: int
    global_role: GlobalRole
    membership_status: MembershipStatus | None
    club_role: ClubRole | None = Field(description="Only set for accepted members")
    can_manage_events: bool = Field(description="Admin, president or committee leader")
    can_manage_club: bool = Field(description="Admin or president")
