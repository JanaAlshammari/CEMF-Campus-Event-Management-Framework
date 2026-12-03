"""Club model."""

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.club_service.database import Base, table_ref
from shared.database import TimestampMixin

if TYPE_CHECKING:
    from services.club_service.models.college import College
    from services.club_service.models.membership import Membership


class Club(TimestampMixin, Base):
    """A student club. The logo file is on disk; only its path is stored here.

    Profile fields added later carry a ``server_default`` so `init_db` can add them to
    an existing table without losing data.
    """

    __tablename__ = "clubs"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    # The club's Arabic name and bio, shown next to the English ones ("" when not set).
    name_ar: Mapped[str] = mapped_column(String(150), default="", server_default="")
    description: Mapped[str] = mapped_column(Text, default="")
    description_ar: Mapped[str] = mapped_column(Text, default="", server_default="")
    activities: Mapped[str] = mapped_column(Text, default="")
    logo_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # --- profile ---------------------------------------------------------------
    founded_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The college the club belongs to (Clubs page tabs). Removing a college unlinks its clubs.
    college_id: Mapped[int | None] = mapped_column(
        ForeignKey(table_ref("colleges.id"), ondelete="SET NULL"), nullable=True, index=True
    )
    # Free-text college name from before colleges were a list; shown only when no
    # college is linked, and cleared when one is chosen.
    college: Mapped[str] = mapped_column(String(150), default="", server_default="")
    department: Mapped[str] = mapped_column(String(150), default="", server_default="")
    # [{"year": 2024, "title": "...", "description": "..."}], newest first
    achievements: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    # Past leaders, including ones from before CEMF: [{"name", "role", "term"}]
    leadership_history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )

    # Recruitment window: new membership applications are accepted only between these
    # times (either end may be open; both empty = applications always open).
    registration_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    registration_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    college_ref: Mapped["College | None"] = relationship(lazy="selectin")
    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="club", cascade="all, delete-orphan"
    )

    __table_args__ = (
        # Club names are unique regardless of letter case.
        Index("uq_clubs_name_lower", func.lower(name), unique=True),
        CheckConstraint(
            "founded_year IS NULL OR founded_year BETWEEN 1900 AND 2100", name="founded_year"
        ),
        CheckConstraint(
            "registration_start IS NULL OR registration_end IS NULL "
            "OR registration_end > registration_start",
            name="registration_window",
        ),
    )
