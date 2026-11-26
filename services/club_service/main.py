"""Club & Membership Management service (port 8001).

Run from the project root:
    uvicorn services.club_service.main:app --reload --port 8001
"""

from services.club_service.routes import ROUTERS
from shared.app_factory import create_service_app

app = create_service_app(
    title="CEMF Club & Membership Service",
    description=(
        "Authentication (JWT), users and global roles, clubs, membership applications "
        "and club-scoped roles (President / Committee Leader)."
    ),
    routers=ROUTERS,
)
