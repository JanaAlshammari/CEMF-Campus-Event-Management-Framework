"""FastAPI routers for the Resource & Equipment service."""

from services.resource_service.routes import bookings, internal, resources

ROUTERS = [resources.router, bookings.router, internal.router]

__all__ = ["ROUTERS"]
