"""FastAPI routers for the Club & Membership service."""

from services.club_service.routes import (
    announcements,
    auth,
    clubs,
    colleges,
    internal,
    memberships,
    notifications,
    posts,
    profiles,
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
    notifications.router,
    profiles.router,
    internal.router,
]

__all__ = ["ROUTERS"]
