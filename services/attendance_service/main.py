"""Attendance Tracking & Certification service (port 8004).

Run from the project root:
    uvicorn services.attendance_service.main:app --reload --port 8004

Depends on the Event Management, Club & Membership and Registration & Ticketing
services.
"""

from services.attendance_service.routes import ROUTERS
from shared.app_factory import create_service_app

app = create_service_app(
    title="CEMF Attendance & Certification Service",
    description=(
        "Event check-in by QR scan or manual ticket code (one check-in per ticket), live "
        "attendance counts, and automatic PDF certificates of attendance."
    ),
    routers=ROUTERS,
)
