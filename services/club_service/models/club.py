"""Club model."""

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.club_service.database import Base
from shared.database import TimestampMixin

if TYPE_CHECKING:
    from services.club_service.models.membership import Membership


class Club(TimestampMixin, Base):
    """A student club. The logo file is on disk; only its path is stored here."""

    __tablename__ = "clubs"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str] = mapped_column(Text, default="")
    activities: Mapped[str] = mapped_column(Text, default="")
    logo_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="club", cascade="all, delete-orphan"
    )

    __table_args__ = (
        # Club names are unique regardless of letter case.
        Index("uq_clubs_name_lower", func.lower(name), unique=True),
    )
