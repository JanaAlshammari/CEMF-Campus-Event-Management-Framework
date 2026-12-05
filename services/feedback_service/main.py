"""Feedback & Evaluation service (port 8005).

Run from the project root:
    uvicorn services.feedback_service.main:app --reload --port 8005

Depends on the Event Management, Club & Membership and Attendance & Certification
services.
"""

from services.feedback_service.routes import ROUTERS
from shared.app_factory import create_service_app

app = create_service_app(
    title="CEMF Feedback & Evaluation Service",
    description=(
        "Post-event surveys: one response per attending student after the event, and "
        "reports with average rating, response count and rating distribution, plus "
        "Arabic/English sentiment analysis of the comments."
    ),
    routers=ROUTERS,
)
