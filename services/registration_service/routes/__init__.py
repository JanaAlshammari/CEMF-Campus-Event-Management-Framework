"""FastAPI routers for the Registration & Ticketing service."""

from services.registration_service.routes import internal, registrations

ROUTERS = [registrations.router, internal.router]

__all__ = ["ROUTERS"]
