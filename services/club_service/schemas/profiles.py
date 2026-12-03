"""Student profile, club roster and club post schemas."""

import re
from datetime import datetime
from typing import Annotated
from urllib.parse import urlparse

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from services.club_service.models.enums import GlobalRole
from services.club_service.schemas.users import FullName, NationalId
from shared.auth import ClubRole

_X_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_LINKEDIN_HOSTS = {"linkedin.com", "www.linkedin.com"}
_X_HOSTS = {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}


def _as_url(value: str) -> tuple[str, str]:
    """Parse a link typed with or without https:// and return (host, path)."""
    if not re.match(r"^https?://", value, re.IGNORECASE):
        value = "https://" + value
    parsed = urlparse(value)
    return parsed.netloc.lower(), parsed.path


def normalize_linkedin(value: str) -> str:
    """Accept only LinkedIn links; always store them as https://www.linkedin.com/..."""
    value = value.strip()
    if not value:
        return ""
    host, path = _as_url(value)
    if host not in _LINKEDIN_HOSTS and not host.endswith(".linkedin.com"):
        raise ValueError("Enter a LinkedIn link, e.g. https://www.linkedin.com/in/your-name")
    path = path.rstrip("/")
    if not path.strip("/"):
        raise ValueError("Enter the link to your LinkedIn profile, not just linkedin.com")
    return f"https://www.linkedin.com{path}"


def normalize_x(value: str) -> str:
    """Accept an X (Twitter) link or @handle; always store https://x.com/<handle>."""
    value = value.strip()
    if not value:
        return ""
    if value.startswith("@"):
        handle = value[1:]
    else:
        host, path = _as_url(value)
        if host not in _X_HOSTS:
            raise ValueError("Enter an X link (https://x.com/your-handle) or @your-handle")
        handle = path.strip("/").split("/")[0]
    if not _X_HANDLE.match(handle):
        raise ValueError("X handles are 1-15 letters, digits or underscores")
    return f"https://x.com/{handle}"


LinkedInUrl = Annotated[str, Field(max_length=255), AfterValidator(normalize_linkedin)]
XUrl = Annotated[str, Field(max_length=255), AfterValidator(normalize_x)]
Major = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
Department = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)]
Bio = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
PostBody = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


# ---------------------------------------------------------------- profile


class ProfileUpdate(BaseModel):
    """The student edits their own profile; only provided fields change.

    Send `college_id: null` to clear the college and "" to clear a text field or link.
    `national_id` (10 digits) is used for volunteering records and is only shown to you
    and to admins.
    """

    full_name: FullName | None = None
    major: Major | None = None
    college_id: int | None = None
    department: Department | None = None
    bio: Bio | None = None
    linkedin_url: LinkedInUrl | None = Field(
        default=None, examples=["https://www.linkedin.com/in/sara-alqahtani"]
    )
    x_url: XUrl | None = Field(default=None, examples=["@sara_codes"])
    national_id: NationalId = Field(default=None, examples=["1098765432"])


class ProfileClub(BaseModel):
    """A club the user belongs to, with their role."""

    club_id: int
    club_name: str
    club_role: ClubRole
    logo_url: str | None
    since: datetime | None


class ProfileFavorite(BaseModel):
    """A favorite club (shown only on your own profile)."""

    club_id: int
    club_name: str
    logo_url: str | None
    college_short_name: str


class ProfileOut(BaseModel):
    """A user's profile. Email and favorites appear only on your own; the university ID
    and National ID on your own and to admins."""

    id: int
    full_name: str
    role: GlobalRole
    major: str
    college_id: int | None
    college: str
    college_short_name: str
    college_name_ar: str
    department: str
    bio: str
    linkedin_url: str
    x_url: str
    avatar_url: str | None
    member_since: datetime
    clubs: list[ProfileClub]
    is_me: bool
    email: str | None = Field(default=None, description="Only on your own profile")
    favorites: list[ProfileFavorite] | None = Field(
        default=None, description="Only on your own profile"
    )
    university_id: str | None = Field(default=None, description="Your own profile, or admins")
    national_id: str | None = Field(default=None, description="Your own profile, or admins")


# ---------------------------------------------------------------- roster


class RosterMember(BaseModel):
    """A club member as listed on the club page (no contact details)."""

    user_id: int
    full_name: str
    avatar_url: str | None
    major: str
    club_role: ClubRole
    since: datetime | None


# ---------------------------------------------------------------- posts


class PostCreate(BaseModel):
    """A new post in the club feed (Arabic or English, up to 2000 characters, public)."""

    body: PostBody


class PostUpdate(BaseModel):
    """Edit your own post."""

    body: PostBody


class PostAuthor(BaseModel):
    """Who wrote a post."""

    id: int
    full_name: str
    avatar_url: str | None
    club_role: ClubRole | None = Field(description="Their role in the club (null if they left)")


class PostOut(BaseModel):
    """A club post, with what the caller may do with it."""

    id: int
    club_id: int
    club_name: str
    author: PostAuthor
    body: str
    created_at: datetime
    edited_at: datetime | None
    can_edit: bool
    can_delete: bool
