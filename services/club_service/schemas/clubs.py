"""Club, club profile and club-access schemas."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

from services.club_service.schemas.users import UserBrief
from shared.auth import ClubRole
from shared.schemas import ClubAccessInfo

ClubName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)]
FoundedYear = Annotated[int, Field(ge=1900, le=2100)]
MAX_PROFILE_ITEMS = 50

# "open": applications accepted now; "not_open_yet": before registration_start;
# "closed": after registration_end.
ApplicationsStatus = Literal["open", "not_open_yet", "closed"]


def _check_window(start: datetime | None, end: datetime | None) -> None:
    if start is not None and end is not None and end <= start:
        raise ValueError("registration_end must be after registration_start")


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
    name_ar: ShortText = Field(default="", description="Arabic name, e.g. نادي البرمجة")
    description: LongText = ""
    description_ar: LongText = Field(default="", description="Arabic bio")
    activities: LongText = ""
    founded_year: FoundedYear | None = None
    college_id: int | None = Field(default=None, description="From GET /colleges")
    college: ShortText = Field(default="", description="Free-text college, if no college_id")
    department: ShortText = ""
    achievements: list[Achievement] = Field(default_factory=list, max_length=MAX_PROFILE_ITEMS)
    leadership_history: list[PastLeader] = Field(default_factory=list, max_length=MAX_PROFILE_ITEMS)
    president_user_id: int | None = None
    registration_start: AwareDatetime | None = None
    registration_end: AwareDatetime | None = None

    @model_validator(mode="after")
    def _window(self) -> Self:
        _check_window(self.registration_start, self.registration_end)
        return self


class ClubUpdate(BaseModel):
    """Club profile update; only provided fields change. `is_active` is admin-only.

    Send `founded_year: null` or `college_id: null` to clear them; lists replace the
    stored list. Choosing a `college_id` clears the old free-text `college`.
    `registration_start` / `registration_end` set the window in which new membership
    applications are accepted (`null` removes that end of the window).
    """

    name: ClubName | None = None
    name_ar: ShortText | None = None
    description: LongText | None = None
    description_ar: LongText | None = None
    activities: LongText | None = None
    founded_year: FoundedYear | None = None
    college_id: int | None = None
    college: ShortText | None = None
    department: ShortText | None = None
    achievements: list[Achievement] | None = Field(default=None, max_length=MAX_PROFILE_ITEMS)
    leadership_history: list[PastLeader] | None = Field(default=None, max_length=MAX_PROFILE_ITEMS)
    is_active: bool | None = None
    registration_start: AwareDatetime | None = None
    registration_end: AwareDatetime | None = None

    @model_validator(mode="after")
    def _window(self) -> Self:
        _check_window(self.registration_start, self.registration_end)
        return self


class ClubOut(BaseModel):
    """Club profile as shown to users."""

    id: int
    name: str
    name_ar: str = Field(default="", description="Arabic name (empty if not set)")
    description: str
    description_ar: str = Field(default="", description="Arabic bio (empty if not set)")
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
    registration_start: datetime | None = Field(
        default=None, description="Applications open at (null: no start limit)"
    )
    registration_end: datetime | None = Field(
        default=None, description="Applications close at (null: no end limit)"
    )
    applications_open: bool = Field(
        default=True, description="Whether new membership applications are accepted now"
    )
    applications_status: ApplicationsStatus = "open"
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
