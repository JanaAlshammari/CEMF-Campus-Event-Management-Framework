"""FastAPI routers for the Attendance & Certification service."""

from services.attendance_service.routes import (
    activities,
    certificates,
    checkins,
    internal,
    kiosk,
    team,
    volunteering,
)

ROUTERS = [
    checkins.router,
    team.router,
    kiosk.router,
    certificates.router,
    volunteering.router,
    activities.router,
    internal.router,
]

__all__ = ["ROUTERS"]
