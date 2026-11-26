"""Password hashing (bcrypt) and JWT access tokens."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

import jwt
from passlib.context import CryptContext

from shared.config import get_settings
from shared.errors import UnauthorizedError


@lru_cache
def _pwd_context(rounds: int) -> CryptContext:
    """Return a bcrypt context for the given cost factor."""
    return CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=rounds)


@lru_cache
def _dummy_hash(rounds: int) -> str:
    """Hash checked when a user doesn't exist, so timing never reveals registered emails."""
    return _pwd_context(rounds).hash("cemf-dummy-password")


def hash_password(password: str) -> str:
    """Return a bcrypt hash of `password`."""
    return _pwd_context(get_settings().bcrypt_rounds).hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Check `password` against a stored hash. A missing hash always fails (in constant time)."""
    rounds = get_settings().bcrypt_rounds
    if password_hash is None:
        _pwd_context(rounds).verify(password, _dummy_hash(rounds))
        return False
    return _pwd_context(rounds).verify(password, password_hash)


def create_access_token(
    user_id: int, role: str, email: str, extra_claims: dict[str, Any] | None = None
) -> tuple[str, int]:
    """Create a signed JWT for a user. Returns ``(token, expires_in_seconds)``."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires_in = settings.jwt_expire_minutes * 60
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "email": email,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
    }
    if extra_claims:
        payload.update(extra_claims)
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_in


def decode_access_token(token: str) -> dict[str, Any]:
    """Validate a JWT and return its claims, or raise UnauthorizedError."""
    settings = get_settings()
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "role"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Token has expired, please log in again") from exc
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid authentication token") from exc
    if claims.get("type") != "access":
        raise UnauthorizedError("Invalid authentication token")
    return claims
