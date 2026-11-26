"""FastAPI routers for the Attendance & Certification service."""

from services.attendance_service.routes import certificates, checkins

ROUTERS = [checkins.router, certificates.router]

__all__ = ["ROUTERS"]
