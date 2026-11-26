"""User account model."""

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.club_service.database import Base
from services.club_service.models.enums import GlobalRole, enum_column_type
from shared.database import TimestampMixin

if TYPE_CHECKING:
    from services.club_service.models.membership import Membership


class User(TimestampMixin, Base):
    """A CEMF account. `role` is the global role; club roles live on Membership."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)  # stored lowercase
    full_name: Mapped[str] = mapped_column(String(150))
    university_id: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[GlobalRole] = mapped_column(
        enum_column_type(GlobalRole, "global_role"), default=GlobalRole.STUDENT
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="user",
        foreign_keys="Membership.user_id",
        cascade="all, delete-orphan",
    )
