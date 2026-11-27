"""Pydantic models shared by several services (pagination and cross-service contracts)."""

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from shared.auth import ClubRole, GlobalRole

T = TypeVar("T")


class ORMModel(BaseModel):
    """Base for response models read from SQLAlchemy objects."""

    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    """A page of results with pagination metadata."""

    items: list[T]
    total: int
    limit: int
    offset: int


class ClubAccessInfo(BaseModel):
    """Contract of ``GET /api/v1/clubs/{club_id}/access`` (Club & Membership service).

    Returned by the Club service and parsed by every service that needs a
    club-scoped permission check, so all services agree on its shape.
    """

    club_id: int
    club_name: str
    user_id: int
    global_role: GlobalRole
    club_is_active: bool
    membership_status: str | None
    club_role: ClubRole | None = Field(description="Only set for accepted members")
    can_manage_events: bool = Field(description="Admin, president or committee leader")
    can_review_applications: bool = Field(
        default=False, description="Admin, president or committee leader"
    )
    can_manage_club: bool = Field(description="Admin or president")
