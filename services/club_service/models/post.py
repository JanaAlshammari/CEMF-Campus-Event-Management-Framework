"""Club posts: updates shared by members, readable by every logged-in student."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.club_service.database import Base, table_ref
from shared.database import TimestampMixin

if TYPE_CHECKING:
    from services.club_service.models.club import Club
    from services.club_service.models.user import User


class ClubPost(TimestampMixin, Base):
    """A post in a club's feed, written by an accepted member.

    Posts are public to all logged-in students (club Posts tab and the author's
    profile). Official announcements posted as the club are a separate feature.
    """

    __tablename__ = "club_posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey(table_ref("clubs.id"), ondelete="CASCADE"))
    author_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("users.id"), ondelete="CASCADE"), index=True
    )
    body: Mapped[str] = mapped_column(Text)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    club: Mapped["Club"] = relationship(lazy="selectin")
    author: Mapped["User"] = relationship(lazy="selectin")

    __table_args__ = (Index("ix_club_posts_club_created", "club_id", "created_at"),)
