"""Enumerations used by the Club & Membership models."""

from enum import StrEnum

from shared.auth import ClubRole, GlobalRole
from shared.enums import enum_column_type

__all__ = [
    "AnnouncementAudience",
    "AnnouncementKind",
    "ChannelKind",
    "ClubRole",
    "GlobalRole",
    "MembershipStatus",
    "NotificationKind",
    "enum_column_type",
]


class MembershipStatus(StrEnum):
    """Lifecycle of a club membership application."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class AnnouncementAudience(StrEnum):
    """Who can see an official club announcement."""

    PUBLIC = "public"  # every student: club page and the campus feed
    MEMBERS = "members"  # only the club's accepted members


class AnnouncementKind(StrEnum):
    """What an announcement is about (shown as a label and used for notifications)."""

    GENERAL = "general"
    WORKSHOP = "workshop"  # a workshop or event
    VOLUNTEER_CALL = "volunteer_call"


class NotificationKind(StrEnum):
    """Why a user got a notification."""

    APPLICATION_ACCEPTED = "application_accepted"
    APPLICATION_REJECTED = "application_rejected"
    ANNOUNCEMENT = "announcement"
    VOLUNTEER_CALL = "volunteer_call"
    EVENT_PUBLISHED = "event_published"
    BOOKING_APPROVED = "booking_approved"  # a venue / equipment request was approved
    BOOKING_REJECTED = "booking_rejected"


class ChannelKind(StrEnum):
    """The three kinds of club chat groups."""

    MEMBERS = "members"  # every accepted member of the club
    COMMITTEE = "committee"  # one committee: its members, its leader and the president
    LEADERSHIP = "leadership"  # the president and the committee leaders
