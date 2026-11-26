"""Domain exceptions and JSON error handlers shared by all services.

Business logic raises the exceptions below (never FastAPI's HTTPException),
which keeps the `services/` layer independent of HTTP. The handlers convert
them into consistent JSON responses: ``{"detail": "<message>"}``.
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger("cemf")


class AppError(Exception):
    """Base class for expected errors that map to an HTTP status code."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    default_message: str = "Bad request"

    def __init__(self, message: str | None = None, reason: str | None = None) -> None:
        """Create the error with a human-readable message and an optional machine-readable
        `reason` code (returned as ``{"detail": ..., "reason": ...}``)."""
        self.message = message or self.default_message
        self.reason = reason
        super().__init__(self.message)


class BadRequestError(AppError):
    """The request breaks a business rule (400)."""


class UnauthorizedError(AppError):
    """Missing, invalid or expired credentials (401)."""

    status_code = status.HTTP_401_UNAUTHORIZED
    default_message = "Not authenticated"


class ForbiddenError(AppError):
    """Authenticated, but not allowed to perform this action (403)."""

    status_code = status.HTTP_403_FORBIDDEN
    default_message = "You do not have permission to perform this action"


class NotFoundError(AppError):
    """The requested resource does not exist (404)."""

    status_code = status.HTTP_404_NOT_FOUND
    default_message = "Resource not found"


class ConflictError(AppError):
    """The request conflicts with the current state, e.g. a duplicate (409)."""

    status_code = status.HTTP_409_CONFLICT
    default_message = "Conflict with existing data"


class ServiceUnavailableError(AppError):
    """A downstream service could not be reached in time (503)."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_message = "A required service is temporarily unavailable"


def register_error_handlers(app: FastAPI) -> None:
    """Attach the standard JSON error handlers to a FastAPI app."""

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        content = {"detail": exc.message}
        if exc.reason:
            content["reason"] = exc.reason
        return JSONResponse(status_code=exc.status_code, content=content, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # The SRS uses 400 for invalid input, so validation errors are returned as 400.
        errors = [
            {
                "field": ".".join(str(p) for p in err.get("loc", []) if p != "body"),
                "message": err.get("msg", "Invalid value"),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=jsonable_encoder({"detail": "Invalid request data", "errors": errors}),
        )

    @app.exception_handler(Exception)
    async def _unhandled_error(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error", exc_info=exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error"},
        )
