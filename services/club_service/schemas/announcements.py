"""Club announcement and notification schemas."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from services.club_service.models.enums import (
    AnnouncementAudience,
    AnnouncementKind,
    NotificationKind,
)

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


# ---------------------------------------------------------------- announcements


class AnnouncementCreate(BaseModel):
    """An organiser posts an announcement as the club.

    `audience`: `public` (every student, also in the campus feed) or `members` (only the
    club's members). `kind`: `general`, `workshop` (a workshop or event) or
    `volunteer_call`. `event_id` optionally links one of the club's events.
    """

    title: Title
    body: Body
    audience: AnnouncementAudience
    kind: AnnouncementKind = AnnouncementKind.GENERAL
    event_id: int | None = Field(default=None, ge=1)


class AnnouncementUpdate(BaseModel):
    """Edit an announcement; only provided fields change (`event_id: null` unlinks)."""

    title: Title | None = None
    body: Body | None = None
    audience: AnnouncementAudience | None = None
    kind: AnnouncementKind | None = None
    event_id: int | None = Field(default=None, ge=1)


class AnnouncementAuthor(BaseModel):
    """Who posted it on behalf of the club."""

    id: int
    full_name: str


class AnnouncementOut(BaseModel):
    """An announcement with its club and what the caller may do with it."""

    id: int
    club_id: int
    club_name: str
    club_logo_url: str | None
    college_short_name: str
    audience: AnnouncementAudience
    kind: AnnouncementKind
    title: str
    body: str
    event_id: int | None
    author: AnnouncementAuthor | None
    created_at: datetime
    edited_at: datetime | None
    can_manage: bool


class FeedClub(BaseModel):
    """A club in the announcements feed's club filter."""

    id: int
    name: str
    is_member: bool = Field(description="In My clubs: the viewer is a member (else a favorite)")


# ---------------------------------------------------------------- notifications


NotificationCategory = Literal["clubs", "followed", "events", "bookings", "other"]


class NotificationOut(BaseModel):
    """One notification."""

    id: int
    kind: NotificationKind
    title: str
    body: str
    link: str
    club_id: int | None
    created_at: datetime
    read_at: datetime | None
    category: NotificationCategory = Field(
        default="other",
        description="clubs (your clubs & committees), followed (favorited clubs), events "
        "(events & certificates), bookings or other",
    )


class CategoryCount(BaseModel):
    """How many notifications a category has, and how many are unread."""

    total: int
    unread: int


class NotificationSummary(BaseModel):
    """Counts for the Notifications page tabs."""

    unread_count: int
    categories: dict[NotificationCategory, CategoryCount]


class NotificationPage(BaseModel):
    """A page of notifications plus the unread count for the bell."""

    items: list[NotificationOut]
    total: int
    limit: int
    offset: int
    unread_count: int


class UnreadCount(BaseModel):
    """How many unread notifications the user has."""

    unread_count: int


class MarkedRead(BaseModel):
    """How many notifications were marked as read."""

    updated: int


class BookingDecisionNotice(BaseModel):
    """Sent by the Resource service when an admin decides a venue/equipment request."""

    booking_id: int
    approved: bool
    resource_name: str = Field(max_length=150)
    start_time: datetime
    end_time: datetime
    booked_by_user_id: int
    note: str | None = Field(default=None, max_length=500)


class EventPublishedNotice(BaseModel):
    """Sent by the Event service when an event is published (internal)."""

    event_id: int
    title: str = Field(max_length=200)
    start_time: datetime
    location: str = Field(default="", max_length=200)
    published_by_user_id: int | None = None
