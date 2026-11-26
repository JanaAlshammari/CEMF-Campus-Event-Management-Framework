"""Tests for password hashing and JWT helpers."""

import pytest

from shared.errors import UnauthorizedError
from shared.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_is_hashed_with_bcrypt():
    hashed = hash_password("Secret123")
    assert hashed != "Secret123"
    assert hashed.startswith("$2")
    assert verify_password("Secret123", hashed)
    assert not verify_password("Wrong123", hashed)


def test_missing_hash_never_verifies():
    assert verify_password("anything", None) is False


def test_token_roundtrip_and_expiry_setting():
    token, expires_in = create_access_token(7, "admin", "a@example.edu")
    claims = decode_access_token(token)
    assert claims["sub"] == "7"
    assert claims["role"] == "admin"
    assert expires_in == 480 * 60


def test_garbage_token_is_rejected():
    with pytest.raises(UnauthorizedError):
        decode_access_token("not-a-jwt")
