"""FastAPI routers for the Event Management service."""

from services.event_service.routes import club_bookings, events

ROUTERS = [events.router, club_bookings.router]

__all__ = ["ROUTERS"]
