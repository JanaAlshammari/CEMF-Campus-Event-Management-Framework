"""FastAPI routers for the Attendance & Certification service."""

from services.attendance_service.routes import certificates, checkins, internal

ROUTERS = [checkins.router, certificates.router, internal.router]

__all__ = ["ROUTERS"]
