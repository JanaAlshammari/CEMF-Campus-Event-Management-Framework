"""FastAPI routers for the Club & Membership service."""

from services.club_service.routes import auth, clubs, colleges, internal, memberships, users

ROUTERS = [
    auth.router,
    users.router,
    colleges.router,
    clubs.router,
    memberships.router,
    internal.router,
]

__all__ = ["ROUTERS"]
