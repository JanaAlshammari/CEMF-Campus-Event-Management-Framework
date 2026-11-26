"""FastAPI routers for the Event Management service."""

from services.event_service.routes import events

ROUTERS = [events.router]

__all__ = ["ROUTERS"]
