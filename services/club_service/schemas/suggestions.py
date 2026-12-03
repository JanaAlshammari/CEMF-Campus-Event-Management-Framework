"""Suggestion box schemas."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from services.club_service.models.enums import SuggestionCategory, SuggestionStatus

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=150)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=3000)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class SuggestionCreate(BaseModel):
    """A student's suggestion (Arabic or English)."""

    category: SuggestionCategory
    title: Title
    body: Body


class SuggestionReview(BaseModel):
    """An admin updates a suggestion; only provided fields change."""

    status: SuggestionStatus | None = None
    admin_note: Note | None = Field(default=None, description="Shown to the student")


class SuggestionAuthor(BaseModel):
    """Who sent a suggestion (admins only)."""

    id: int
    full_name: str
    email: str


class SuggestionOut(BaseModel):
    """A suggestion. `author` is only filled for admins."""

    id: int
    category: SuggestionCategory
    title: str
    body: str
    status: SuggestionStatus
    admin_note: str
    created_at: datetime
    reviewed_at: datetime | None
    author: SuggestionAuthor | None = None


class SuggestionPage(BaseModel):
    """A page of suggestions, with how many are still new."""

    items: list[SuggestionOut]
    total: int
    new_count: int
    limit: int
    offset: int


class CertificateNotice(BaseModel):
    """Internal: tell a student that a certificate was published to them."""

    user_id: int
    title: str = Field(max_length=255)
    body: str = Field(default="", max_length=500)
    link: str = Field(default="", max_length=255)
    club_id: int | None = None


class CertificateNotices(BaseModel):
    """Internal: several published-certificate notices at once."""

    items: list[CertificateNotice] = Field(max_length=1000)
