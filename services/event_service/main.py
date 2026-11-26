"""Event Management service (port 8002).

Run from the project root:
    uvicorn services.event_service.main:app --reload --port 8002

Depends on the Club & Membership service (role checks) and the Resource &
Equipment service (bookings) being reachable at their configured URLs.
"""

from services.event_service.routes import ROUTERS
from shared.app_factory import create_service_app

app = create_service_app(
    title="CEMF Event Management Service",
    description=(
        "Club events: creation with date validation, draft/published/cancelled lifecycle, "
        "student-visible published events, and resource booking via the Resource service."
    ),
    routers=ROUTERS,
)
