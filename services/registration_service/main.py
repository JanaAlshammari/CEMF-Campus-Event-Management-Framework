"""Registration & Ticketing service (port 8003).

Run from the project root:
    uvicorn services.registration_service.main:app --reload --port 8003

Depends on the Event Management service (event details, capacity, status) and
the Club & Membership service (organiser checks, attendee names).
"""

from services.registration_service.routes import ROUTERS
from shared.app_factory import create_service_app

app = create_service_app(
    title="CEMF Registration & Ticketing Service",
    description=(
        "Event seat registration with capacity limits (one seat per student), QR tickets "
        "and cancellation."
    ),
    routers=ROUTERS,
)
