"""Project-wide pytest setup.

Points every service at the separate test database (TEST_DATABASE_URL), so
tests can never touch your development data, and replaces secrets and storage
with throwaway values.

This runs at import time on purpose: pytest imports this root conftest before
any other conftest or test module, so the overrides are in place before
anything reads the settings (e.g. module-level test tokens).
"""

import os
import tempfile

from shared.config import get_settings


def _use_test_settings() -> None:
    """Override settings for the whole test session."""
    settings = get_settings()
    if settings.test_database_url == settings.database_url:
        raise RuntimeError("TEST_DATABASE_URL must point to a different database than DATABASE_URL")

    os.environ["DATABASE_URL"] = settings.test_database_url
    os.environ["JWT_SECRET_KEY"] = "test-secret-key-for-pytest-only-0123456789"
    os.environ["INTERNAL_SERVICE_KEY"] = "test-internal-service-key"
    os.environ["BCRYPT_ROUNDS"] = "4"  # fast hashing for tests
    os.environ["EMAIL_BACKEND"] = "memory"  # emails are captured, never sent
    os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="cemf-test-storage-")
    get_settings.cache_clear()


_use_test_settings()
