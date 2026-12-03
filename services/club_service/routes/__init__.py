"""FastAPI routers for the Club & Membership service."""

from services.club_service.routes import (
    announcements,
    auth,
    chat,
    clubs,
    colleges,
    internal,
    memberships,
    notifications,
    posts,
    profiles,
    suggestions,
    users,
)

ROUTERS = [
    auth.router,
    users.router,
    colleges.router,
    clubs.router,
    memberships.router,
    posts.router,
    announcements.router,
    chat.router,
    notifications.router,
    profiles.router,
    suggestions.router,
    internal.router,
]

__all__ = ["ROUTERS"]
