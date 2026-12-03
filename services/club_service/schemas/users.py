"""User and authentication schemas."""

import re
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints

from services.club_service.models.enums import GlobalRole
from services.club_service.schemas.common import ORMModel

_UNIVERSITY_ID_RE = re.compile(r"^\d{6,20}$")
_NATIONAL_ID_RE = re.compile(r"^\d{10}$")


def _check_password_strength(value: str) -> str:
    """Require at least one letter and one digit."""
    if not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
        raise ValueError("Password must contain at least one letter and one digit")
    return value


def _check_university_id(value: str | None) -> str | None:
    """University IDs are 6-20 digits."""
    if value is not None and not _UNIVERSITY_ID_RE.match(value):
        raise ValueError("University ID must be 6-20 digits")
    return value


def _check_national_id(value: str | None) -> str | None:
    """National IDs are exactly 10 digits; "" clears the field."""
    if value == "":
        return None
    if value is not None and not _NATIONAL_ID_RE.match(value):
        raise ValueError("National ID must be exactly 10 digits")
    return value


# bcrypt only uses the first 72 bytes, so longer passwords are rejected outright.
Password = Annotated[
    str, Field(min_length=8, max_length=72), AfterValidator(_check_password_strength)
]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
UniversityId = Annotated[
    str | None,
    StringConstraints(strip_whitespace=True),
    AfterValidator(_check_university_id),
]
NationalId = Annotated[
    str | None,
    StringConstraints(strip_whitespace=True),
    AfterValidator(_check_national_id),
]
Email = Annotated[EmailStr, AfterValidator(lambda v: v.lower())]


def _require_national_id(value: str) -> str:
    """Sign-up needs a real 10-digit National ID (no "" to clear it)."""
    if not _NATIONAL_ID_RE.match(value):
        raise ValueError("National ID must be exactly 10 digits")
    return value


# Sign-up only: both IDs are mandatory there. Other forms (profile, admin) keep them optional,
# so accounts created before they were required stay valid.
RequiredUniversityId = Annotated[
    str, StringConstraints(strip_whitespace=True), AfterValidator(_check_university_id)
]
RequiredNationalId = Annotated[
    str, StringConstraints(strip_whitespace=True), AfterValidator(_require_national_id)
]


class RegisterRequest(BaseModel):
    """Public student self-registration (university ID and National ID are required)."""

    email: Email
    full_name: FullName
    university_id: RequiredUniversityId
    national_id: RequiredNationalId
    password: Password


class LoginRequest(BaseModel):
    """Login credentials."""

    email: Email
    password: str = Field(min_length=1, max_length=128)


class UserOut(ORMModel):
    """Public representation of a user (never includes the password hash)."""

    id: int
    email: str
    full_name: str
    university_id: str | None
    national_id: str | None
    role: GlobalRole
    is_active: bool
    created_at: datetime


class UserBrief(ORMModel):
    """Minimal user info embedded in other responses."""

    id: int
    full_name: str
    email: str


class TokenResponse(BaseModel):
    """Successful login response."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Token lifetime in seconds (8 hours)")
    user: UserOut


class UserCreate(BaseModel):
    """Admin creates a user with any global role."""

    email: Email
    full_name: FullName
    university_id: UniversityId = None
    national_id: NationalId = None
    password: Password
    role: GlobalRole = GlobalRole.STUDENT


class UserUpdate(BaseModel):
    """Admin updates a user; only provided fields change."""

    full_name: FullName | None = None
    university_id: UniversityId = None
    national_id: NationalId = Field(
        default=None, description='10 digits; send null or "" to clear it'
    )
    role: GlobalRole | None = None
    is_active: bool | None = None
    password: Password | None = None


class InternalUserOut(ORMModel):
    """User info returned to other services on internal endpoints. Services must not pass
    `national_id` on to club officers (it is for the admin's volunteering export)."""

    id: int
    email: str
    full_name: str
    university_id: str | None
    national_id: str | None
    role: GlobalRole
    is_active: bool
