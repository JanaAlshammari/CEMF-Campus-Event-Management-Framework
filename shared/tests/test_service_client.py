"""Tests for the inter-service HTTP client and the service-key dependency."""

import httpx
import pytest

from shared.auth import require_service_key
from shared.errors import ConflictError, ForbiddenError, ServiceUnavailableError
from shared.service_client import ServiceClient


def _client(handler) -> ServiceClient:
    return ServiceClient("http://club", "Club", transport=httpx.MockTransport(handler))


def test_forwards_token_and_returns_json():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer abc"
        return httpx.Response(200, json={"ok": True})

    assert _client(handler).get("/x", token="abc") == {"ok": True}


def test_internal_calls_send_service_key():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Service-Key"] == "test-internal-service-key"
        return httpx.Response(204)

    assert _client(handler).post("/x", internal=True) is None


def test_downstream_4xx_is_mapped_with_detail():
    client = _client(lambda r: httpx.Response(409, json={"detail": "Already booked"}))
    with pytest.raises(ConflictError, match="Already booked"):
        client.get("/x")


def test_network_error_becomes_503():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ServiceUnavailableError):
        _client(handler).get("/x")


def test_require_service_key():
    require_service_key("test-internal-service-key")
    with pytest.raises(ForbiddenError):
        require_service_key("wrong")
    with pytest.raises(ForbiddenError):
        require_service_key(None)
