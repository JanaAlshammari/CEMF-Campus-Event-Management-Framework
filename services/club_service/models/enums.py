"""Enumerations used by the Club & Membership models."""

from enum import StrEnum

from shared.auth import ClubRole, GlobalRole
from shared.enums import enum_column_type

__all__ = ["ClubRole", "GlobalRole", "MembershipStatus", "enum_column_type"]


class MembershipStatus(StrEnum):
    """Lifecycle of a club membership application."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
