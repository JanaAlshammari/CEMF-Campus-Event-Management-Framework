"""HTTP client for REST calls between services.

Services must talk to each other only through these REST calls, never by
reading another service's tables. Timeouts are short (``SERVICE_TIMEOUT_SECONDS``)
so a slow dependency still yields a failure response in under 3 seconds.
"""

import ssl
import threading
from typing import Any

import certifi
import httpx

from shared.auth import SERVICE_KEY_HEADER
from shared.config import get_settings
from shared.errors import (
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    UnauthorizedError,
)

# Creating an httpx.Client normally builds a fresh TLS context and loads the CA
# bundle, which takes ~0.3-0.5 s on Windows, even for plain-http calls. One shared
# context is built once at import (service startup) and reused by every client, so
# the first call to each service is as fast as the rest (matters for QR check-in).
_SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())

# One pooled client per base URL, shared by all requests (keeps TCP connections
# open between calls instead of reconnecting every time).
_POOLS: dict[str, httpx.Client] = {}
_POOLS_LOCK = threading.Lock()


def _pooled_client(base_url: str) -> httpx.Client:
    """Return the shared httpx client for `base_url`, creating it on first use."""
    with _POOLS_LOCK:
        client = _POOLS.get(base_url)
        if client is None:
            client = httpx.Client(
                base_url=base_url,
                timeout=get_settings().service_timeout_seconds,
                limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
                verify=_SSL_CONTEXT,
            )
            _POOLS[base_url] = client
        return client


_STATUS_TO_ERROR: dict[int, type[AppError]] = {
    400: BadRequestError,
    401: UnauthorizedError,
    403: ForbiddenError,
    404: NotFoundError,
    409: ConflictError,
}


class ServiceClient:
    """Small synchronous JSON client for one downstream service."""

    def __init__(
        self,
        base_url: str,
        service_name: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Create a client for `base_url`; `transport` lets tests inject a mock."""
        self.base_url = base_url.rstrip("/")
        self.service_name = service_name
        self._transport = transport

    def request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        internal: bool = False,
        json: Any = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Send a request and return the decoded JSON body.

        Pass `token` to forward the caller's JWT, or `internal=True` to
        authenticate with the internal service key. Downstream 4xx errors are
        re-raised as the matching AppError; network problems and 5xx errors
        become ServiceUnavailableError.
        """
        settings = get_settings()
        headers: dict[str, str] = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if internal:
            headers[SERVICE_KEY_HEADER] = settings.internal_service_key

        try:
            if self._transport is not None:  # tests inject a mock transport
                with httpx.Client(
                    base_url=self.base_url,
                    timeout=settings.service_timeout_seconds,
                    transport=self._transport,
                    verify=_SSL_CONTEXT,
                ) as client:
                    response = client.request(
                        method, path, headers=headers, json=json, params=params
                    )
            else:
                response = _pooled_client(self.base_url).request(
                    method, path, headers=headers, json=json, params=params
                )
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                f"{self.service_name} service is unavailable, please try again"
            ) from exc

        if response.status_code >= 500:
            raise ServiceUnavailableError(f"{self.service_name} service returned an error")
        if response.status_code >= 400:
            error_cls = _STATUS_TO_ERROR.get(response.status_code, BadRequestError)
            raise error_cls(_extract_detail(response), reason=_extract_reason(response))
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def get(self, path: str, **kwargs: Any) -> Any:
        """Send a GET request (see `request`)."""
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        """Send a POST request (see `request`)."""
        return self.request("POST", path, **kwargs)


def _extract_reason(response: httpx.Response) -> str | None:
    """Return the machine-readable `reason` of a JSON error response (passed on unchanged,
    e.g. `resource_busy` from the Resource service), if any."""
    try:
        reason = response.json().get("reason")
    except (ValueError, AttributeError):
        return None
    return str(reason) if reason else None


def _extract_detail(response: httpx.Response) -> str:
    """Return the `detail` message from a JSON error response, if any."""
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    return str(detail) if detail else f"Request failed with status {response.status_code}"
