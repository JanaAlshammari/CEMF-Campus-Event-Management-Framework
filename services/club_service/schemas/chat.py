"""Committee and club chat (Messages) schemas."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from services.club_service.models.enums import ChannelKind, ClubRole

CommitteeName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)
]
CommitteeDescription = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
MessageBody = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


class Person(BaseModel):
    """A club member as shown in committees and chats."""

    id: int
    full_name: str


# ---------------------------------------------------------------- committees


class CommitteeCreate(BaseModel):
    """The president creates a committee; `leader_user_id` must be a committee leader."""

    name: CommitteeName
    description: CommitteeDescription = ""
    leader_user_id: int | None = Field(default=None, ge=1)


class CommitteeUpdate(BaseModel):
    """Only the provided fields change; `leader_user_id: null` removes the leader."""

    name: CommitteeName | None = None
    description: CommitteeDescription | None = None
    leader_user_id: int | None = Field(default=None, ge=1)


class CommitteeOut(BaseModel):
    """A committee and what the caller may do with it."""

    id: int
    club_id: int
    name: str
    description: str
    leader: Person | None
    member_count: int = Field(description="Committee members, not counting the leader")
    is_member: bool = Field(description="The caller is in this committee (or leads it)")
    can_manage: bool = Field(description="The caller may rename or delete it (president/admin)")
    can_manage_members: bool = Field(description="President, admin or this committee's leader")
    channel_id: int | None = Field(description="Its chat group, if the caller can open it")


class CommitteeMemberAdd(BaseModel):
    """Add an accepted club member to the committee."""

    user_id: int = Field(ge=1)


class CommitteeMemberOut(BaseModel):
    """Someone in a committee."""

    id: int
    full_name: str
    club_role: ClubRole
    is_leader: bool


# ---------------------------------------------------------------- chat


class MessagePreview(BaseModel):
    """The newest message of a channel, for the channel list."""

    author_name: str | None
    body: str
    created_at: datetime


class ChannelOut(BaseModel):
    """A chat group the caller can open."""

    id: int
    club_id: int
    club_name: str
    club_logo_url: str | None
    club_is_active: bool
    kind: ChannelKind
    committee_id: int | None
    name: str
    description: str
    member_count: int
    unread_count: int
    last_message: MessagePreview | None
    can_post: bool = Field(
        description="False for admins (read and moderate only) and when " "the club is inactive"
    )


class ChannelMember(BaseModel):
    """Someone who can read a channel."""

    id: int
    full_name: str
    club_role: ClubRole
    is_committee_leader: bool = Field(description="Leads this committee (committee channels)")


class MessageCreate(BaseModel):
    """Post a message (1 to 2000 characters)."""

    body: MessageBody


class MessageAuthor(BaseModel):
    """Who wrote a message and their club role."""

    id: int
    full_name: str
    club_role: ClubRole | None = Field(description="Null if they are no longer a member")


class MessageOut(BaseModel):
    """One chat message."""

    id: int
    channel_id: int
    author: MessageAuthor | None
    body: str
    created_at: datetime
    edited_at: datetime | None
    is_mine: bool
    can_edit: bool
    can_delete: bool


class MessagePage(BaseModel):
    """Messages oldest first. `has_more`: older messages exist (load with `before_id`)."""

    items: list[MessageOut]
    has_more: bool


class MarkChannelRead(BaseModel):
    """Mark messages as read up to `message_id` (default: the newest)."""

    message_id: int | None = Field(default=None, ge=1)


class ChannelReadOut(BaseModel):
    """The channel's read position after marking."""

    channel_id: int
    last_read_message_id: int
    unread_count: int


class ChatUnreadCount(BaseModel):
    """Unread messages across every channel the caller can read."""

    unread_count: int
