"""Club committees and club chat groups (Messages).

Every club has three kinds of channels:

* ``members``: the whole club (every accepted member, including the president and
  committee leaders);
* ``committee``: one per committee, for its members, its leader and the president;
* ``leadership``: the president and the committee leaders.

Who may read a channel is always worked out from the *current* memberships and roles
(see ``services/chat.py``), so losing a role or leaving a committee removes access at
once. The ``members`` and ``leadership`` channels are created the first time they are
needed; a committee's channel is created with the committee and deleted with it.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.club_service.database import Base, table_ref
from services.club_service.models.enums import ChannelKind, enum_column_type
from shared.database import TimestampMixin, utcnow

if TYPE_CHECKING:
    from services.club_service.models.club import Club
    from services.club_service.models.user import User


class Committee(TimestampMixin, Base):
    """A working group of a club (e.g. Media, Events), led by one committee leader."""

    __tablename__ = "committees"

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("clubs.id"), ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(300), default="", server_default="")
    # Must be an accepted member whose club role is committee_leader; cleared when they
    # lose that role.
    leader_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(table_ref("users.id"), ondelete="SET NULL"), nullable=True
    )

    club: Mapped["Club"] = relationship(lazy="selectin")
    leader: Mapped["User | None"] = relationship(lazy="selectin")
    members: Mapped[list["CommitteeMember"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        Index("uq_committees_club_name", "club_id", text("lower(name)"), unique=True),
    )


class CommitteeMember(Base):
    """A club member placed in a committee (the leader is not listed here)."""

    __tablename__ = "committee_members"

    committee_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("committees.id"), ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("users.id"), ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(lazy="selectin")


class ChatChannel(TimestampMixin, Base):
    """One chat group of a club."""

    __tablename__ = "chat_channels"

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("clubs.id"), ondelete="CASCADE"), index=True
    )
    kind: Mapped[ChannelKind] = mapped_column(enum_column_type(ChannelKind, "channel_kind"))
    committee_id: Mapped[int | None] = mapped_column(
        ForeignKey(table_ref("committees.id"), ondelete="CASCADE"), nullable=True, unique=True
    )

    club: Mapped["Club"] = relationship(lazy="selectin")
    committee: Mapped["Committee | None"] = relationship(lazy="selectin")

    __table_args__ = (
        # one members channel and one leadership channel per club
        Index(
            "uq_chat_channels_club_kind",
            "club_id",
            "kind",
            unique=True,
            postgresql_where=text("committee_id IS NULL"),
        ),
    )


class ChatMessage(TimestampMixin, Base):
    """A message in a channel."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    channel_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("chat_channels.id"), ondelete="CASCADE")
    )
    author_id: Mapped[int | None] = mapped_column(
        ForeignKey(table_ref("users.id"), ondelete="SET NULL"), nullable=True
    )
    body: Mapped[str] = mapped_column(Text)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    author: Mapped["User | None"] = relationship(lazy="selectin")

    __table_args__ = (Index("ix_chat_messages_channel_id", "channel_id", "id"),)


class ChatReadState(Base):
    """The newest message a user has read in a channel (for unread counts)."""

    __tablename__ = "chat_read_states"

    user_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("users.id"), ondelete="CASCADE"), primary_key=True
    )
    channel_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("chat_channels.id"), ondelete="CASCADE"), primary_key=True
    )
    last_read_message_id: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
