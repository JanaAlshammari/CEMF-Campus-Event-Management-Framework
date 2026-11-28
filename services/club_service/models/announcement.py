"""Official club announcements, posted as the club by its organisers."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.club_service.database import Base, table_ref
from services.club_service.models.enums import (
    AnnouncementAudience,
    AnnouncementKind,
    enum_column_type,
)
from shared.database import TimestampMixin

if TYPE_CHECKING:
    from services.club_service.models.club import Club
    from services.club_service.models.user import User


class ClubAnnouncement(TimestampMixin, Base):
    """An announcement from the club (not a member's post).

    `audience` decides who sees it: `public` announcements (workshops, events, calls
    for volunteers open to everyone) appear on the club page and the campus feed for
    every student; `members` announcements are only for the club's accepted members.
    """

    __tablename__ = "club_announcements"

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey(table_ref("clubs.id"), ondelete="CASCADE"))
    author_id: Mapped[int | None] = mapped_column(
        ForeignKey(table_ref("users.id"), ondelete="SET NULL"), nullable=True
    )
    audience: Mapped[AnnouncementAudience] = mapped_column(
        enum_column_type(AnnouncementAudience, "announcement_audience")
    )
    kind: Mapped[AnnouncementKind] = mapped_column(
        enum_column_type(AnnouncementKind, "announcement_kind"),
        default=AnnouncementKind.GENERAL,
    )
    title: Mapped[str] = mapped_column(String(150))
    body: Mapped[str] = mapped_column(Text)
    # Optional link to an event of this club (an id in the Event service; no foreign key
    # because each service owns its own tables).
    event_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    club: Mapped["Club"] = relationship(lazy="selectin")
    author: Mapped["User | None"] = relationship(lazy="selectin")

    __table_args__ = (
        Index("ix_club_announcements_club_created", "club_id", "created_at"),
        Index("ix_club_announcements_audience_created", "audience", "created_at"),
    )
