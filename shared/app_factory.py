"""Builds a FastAPI application with the settings every CEMF service shares."""

from collections.abc import Sequence

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared.config import API_PREFIX, get_settings
from shared.errors import register_error_handlers


def create_service_app(
    title: str,
    description: str,
    routers: Sequence[APIRouter],
    version: str = "0.1.0",
) -> FastAPI:
    """Create a service app with CORS, JSON error handlers, `/health` and versioned routers."""
    settings = get_settings()
    app = FastAPI(title=title, description=description, version=version)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,  # tokens travel in the Authorization header, not cookies
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        # X-Kiosk-Token: the Attendance service's self check-in kiosk (not a user login)
        allow_headers=["Authorization", "Content-Type", "X-Kiosk-Token"],
        expose_headers=["Content-Disposition"],
    )
    register_error_handlers(app)

    for router in routers:
        app.include_router(router, prefix=API_PREFIX)

    @app.get("/health", tags=["meta"], summary="Health check")
    def health() -> dict[str, str]:
        """Return a simple liveness response."""
        return {"status": "ok", "service": title}

    return app
