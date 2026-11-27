"""Club, club profile and club-access schemas."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from services.club_service.schemas.users import UserBrief
from shared.auth import ClubRole
from shared.schemas import ClubAccessInfo

ClubName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)]
FoundedYear = Annotated[int, Field(ge=1900, le=2100)]
MAX_PROFILE_ITEMS = 50


class Achievement(BaseModel):
    """A club achievement or milestone."""

    year: Annotated[int, Field(ge=1900, le=2100)] | None = None
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


class PastLeader(BaseModel):
    """A past leader, including leaders from before the club used CEMF."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
    role: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)] = (
        "President"
    )
    term: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = Field(
        default="", description='e.g. "2023–2024"'
    )


class ClubCreate(BaseModel):
    """Admin creates a club, optionally naming its president straight away."""

    name: ClubName
    description: LongText = ""
    activities: LongText = ""
    founded_year: FoundedYear | None = None
    college_id: int | None = Field(default=None, description="From GET /colleges")
    college: ShortText = Field(default="", description="Free-text college, if no college_id")
    department: ShortText = ""
    achievements: list[Achievement] = Field(default_factory=list, max_length=MAX_PROFILE_ITEMS)
    leadership_history: list[PastLeader] = Field(default_factory=list, max_length=MAX_PROFILE_ITEMS)
    president_user_id: int | None = None


class ClubUpdate(BaseModel):
    """Club profile update; only provided fields change. `is_active` is admin-only.

    Send `founded_year: null` or `college_id: null` to clear them; lists replace the
    stored list. Choosing a `college_id` clears the old free-text `college`.
    """

    name: ClubName | None = None
    description: LongText | None = None
    activities: LongText | None = None
    founded_year: FoundedYear | None = None
    college_id: int | None = None
    college: ShortText | None = None
    department: ShortText | None = None
    achievements: list[Achievement] | None = Field(default=None, max_length=MAX_PROFILE_ITEMS)
    leadership_history: list[PastLeader] | None = Field(default=None, max_length=MAX_PROFILE_ITEMS)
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
    founded_year: int | None
    college_id: int | None
    college: str = Field(description="College name (linked college, else the free-text one)")
    college_short_name: str = ""
    college_name_ar: str = ""
    department: str
    achievements: list[Achievement]
    leadership_history: list[PastLeader]
    is_favorite: bool = Field(default=False, description="Whether the caller favorited this club")
    created_at: datetime


class Leader(BaseModel):
    """A current club leader (name and role only; no contact details)."""

    user_id: int
    full_name: str
    club_role: ClubRole
    since: datetime | None


class ClubProfileOut(ClubOut):
    """The full club profile page: club data plus its current leadership team."""

    leaders: list[Leader] = Field(description="Current president first, then committee leaders")


class FavoriteOut(BaseModel):
    """Result of adding or removing a favorite."""

    club_id: int
    is_favorite: bool


class PresidentAssign(BaseModel):
    """Admin assigns a club president."""

    user_id: int


# Both role levels for one user in one club. The model lives in shared/ because
# other services parse this exact response.
ClubAccessOut = ClubAccessInfo
