"""College model: clubs are grouped by college on the Clubs page."""

from sqlalchemy import Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from services.club_service.database import Base
from shared.database import TimestampMixin


class College(TimestampMixin, Base):
    """A college (or deanship) that clubs belong to.

    `short_name` is the label on the Clubs page tabs (e.g. "Computer Science");
    `name_ar` is the Arabic name shown next to it. Tabs are ordered by `sort_order`.
    """

    __tablename__ = "colleges"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    short_name: Mapped[str] = mapped_column(String(60), default="", server_default="")
    name_ar: Mapped[str] = mapped_column(String(150), default="", server_default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    __table_args__ = (Index("uq_colleges_name_lower", func.lower(name), unique=True),)
