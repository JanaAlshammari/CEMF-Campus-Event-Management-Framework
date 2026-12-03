"""User account model."""

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.club_service.database import Base, table_ref
from services.club_service.models.enums import GlobalRole, enum_column_type
from shared.database import TimestampMixin

if TYPE_CHECKING:
    from services.club_service.models.college import College
    from services.club_service.models.membership import Membership


class User(TimestampMixin, Base):
    """A CEMF account. `role` is the global role; club roles live on Membership."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)  # stored lowercase
    full_name: Mapped[str] = mapped_column(String(150))
    university_id: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True)
    # 10-digit National ID, used for volunteering records. Only the user and admins see it.
    national_id: Mapped[str | None] = mapped_column(
        String(10), unique=True, index=True, nullable=True
    )
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[GlobalRole] = mapped_column(
        enum_column_type(GlobalRole, "global_role"), default=GlobalRole.STUDENT
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # --- profile (self-service; shown on the profile page, never the email) --------
    major: Mapped[str] = mapped_column(String(120), default="", server_default="")
    college_id: Mapped[int | None] = mapped_column(
        ForeignKey(table_ref("colleges.id"), ondelete="SET NULL"), nullable=True, index=True
    )
    department: Mapped[str] = mapped_column(String(150), default="", server_default="")
    bio: Mapped[str] = mapped_column(Text, default="", server_default="")
    linkedin_url: Mapped[str] = mapped_column(String(255), default="", server_default="")
    x_url: Mapped[str] = mapped_column(String(255), default="", server_default="")
    avatar_path: Mapped[str | None] = mapped_column(String(255), nullable=True)

    college_ref: Mapped["College | None"] = relationship(lazy="selectin")

    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="user",
        foreign_keys="Membership.user_id",
        cascade="all, delete-orphan",
    )

    __table_args__ = (CheckConstraint("national_id ~ '^[0-9]{10}$'", name="national_id_digits"),)
