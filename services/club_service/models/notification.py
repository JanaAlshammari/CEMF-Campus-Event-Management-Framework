"""In-app notifications (the bell in the header)."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from services.club_service.database import Base, table_ref
from services.club_service.models.enums import NotificationKind, enum_column_type
from shared.database import TimestampMixin


class Notification(TimestampMixin, Base):
    """One notification for one user. Unread while `read_at` is null.

    The text is written when the notification is created, so it still reads correctly
    if the club or announcement changes later. `link` is a frontend path to open.
    """

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey(table_ref("users.id"), ondelete="CASCADE"))
    kind: Mapped[NotificationKind] = mapped_column(
        enum_column_type(NotificationKind, "notification_kind")
    )
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(String(500), default="", server_default="")
    link: Mapped[str] = mapped_column(String(255), default="", server_default="")
    club_id: Mapped[int | None] = mapped_column(
        ForeignKey(table_ref("clubs.id"), ondelete="SET NULL"), nullable=True
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_notifications_user_created", "user_id", "created_at"),
        Index("ix_notifications_user_read", "user_id", "read_at"),
    )
