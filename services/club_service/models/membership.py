"""Membership model: a student's application to, and role within, a club."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.club_service.database import Base, table_ref
from services.club_service.models.enums import (
    ClubRole,
    MembershipStatus,
    enum_column_type,
)
from shared.database import TimestampMixin

if TYPE_CHECKING:
    from services.club_service.models.club import Club
    from services.club_service.models.user import User


class Membership(TimestampMixin, Base):
    """Starts as a pending application; once accepted, `club_role` gives club permissions."""

    __tablename__ = "memberships"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("users.id"), ondelete="CASCADE"), index=True
    )
    club_id: Mapped[int] = mapped_column(
        ForeignKey(table_ref("clubs.id"), ondelete="CASCADE"), index=True
    )
    status: Mapped[MembershipStatus] = mapped_column(
        enum_column_type(MembershipStatus, "membership_status"),
        default=MembershipStatus.PENDING,
    )
    club_role: Mapped[ClubRole] = mapped_column(
        enum_column_type(ClubRole, "club_role"), default=ClubRole.MEMBER
    )
    # Free-text motivation from before the application form (older applications only).
    motivation: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Application form: [{"key", "question_en", "question_ar", "answer"}]. The question
    # text is copied so an application still reads correctly if the questions change.
    answers: Mapped[list[dict]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    # The applicant's details as submitted (prefilled from their profile): university ID,
    # major, college, department. Reviewers see what was sent even if the profile changes.
    applicant_details: Mapped[dict] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the current club_role was given (used for "President since 2025").
    role_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(table_ref("users.id"), ondelete="SET NULL"), nullable=True
    )

    user: Mapped["User"] = relationship(back_populates="memberships", foreign_keys=[user_id])
    club: Mapped["Club"] = relationship(back_populates="memberships")
    decided_by: Mapped["User | None"] = relationship(
        foreign_keys=[decided_by_user_id], lazy="selectin"
    )

    __table_args__ = (
        # Database-level guarantees (they also hold under concurrent requests):
        # 1) at most ONE pending-or-accepted membership per student per club
        #    -> "max 1 pending application per club" and no re-applying as a member;
        Index(
            "uq_memberships_open_per_user_club",
            "user_id",
            "club_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'accepted')"),
        ),
        # 2) at most ONE president per club.
        Index(
            "uq_memberships_one_president_per_club",
            "club_id",
            unique=True,
            postgresql_where=text("status = 'accepted' AND club_role = 'president'"),
        ),
        # 3) at most ONE vice president per club.
        Index(
            "uq_memberships_one_vice_president_per_club",
            "club_id",
            unique=True,
            postgresql_where=text("status = 'accepted' AND club_role = 'vice_president'"),
        ),
    )
