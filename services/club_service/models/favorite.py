"""Favorite clubs: any student can bookmark any club, member or not."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from services.club_service.database import Base, table_ref
from shared.database import utcnow


class ClubFavorite(Base):
    """One user's bookmark of one club (the pair is the primary key, so it can't repeat).

    Used for the Favorites filter on the Clubs page and, later, to notify the user
    about the club's announcements and events.
    """

    __tablename__ = "club_favorites"

    user_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("users.id"), ondelete="CASCADE"), primary_key=True
    )
    club_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("clubs.id"), ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
