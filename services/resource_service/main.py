"""Resource & Equipment Management service (port 8006).

Run from the project root:
    uvicorn services.resource_service.main:app --reload --port 8006
"""

from services.resource_service.routes import ROUTERS
from shared.app_factory import create_service_app

app = create_service_app(
    title="CEMF Resource & Equipment Service",
    description=(
        "Bookable rooms, halls, labs and equipment; availability queries; and atomic, "
        "conflict-free resource bookings for club events."
    ),
    routers=ROUTERS,
)
