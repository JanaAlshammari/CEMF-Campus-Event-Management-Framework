"""FastAPI routers for the Feedback & Evaluation service."""

from services.feedback_service.routes import surveys

ROUTERS = [surveys.router]

__all__ = ["ROUTERS"]
