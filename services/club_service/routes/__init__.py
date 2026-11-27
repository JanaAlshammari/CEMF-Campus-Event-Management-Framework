"""FastAPI routers for the Club & Membership service."""

from services.club_service.routes import (
    auth,
    clubs,
    colleges,
    internal,
    memberships,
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
    profiles.router,
    internal.router,
]

__all__ = ["ROUTERS"]
