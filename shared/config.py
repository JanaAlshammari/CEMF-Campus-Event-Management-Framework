"""Central configuration loaded from environment variables / the `.env` file.

Every service reads the same `.env` file at the project root. Values are
validated by Pydantic so a missing or malformed setting fails fast at startup.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent

API_PREFIX: str = "/api/v1"

# Each service owns exactly one PostgreSQL schema inside the shared `cemf` database.
SERVICE_SCHEMAS: dict[str, str] = {
    "club_service": "club_svc",
    "event_service": "event_svc",
    "registration_service": "registration_svc",
    "attendance_service": "attendance_svc",
    "feedback_service": "feedback_svc",
    "resource_service": "resource_svc",
}

# Placeholder values from .env.example that must never be used for real.
PLACEHOLDER_PREFIX: str = "CHANGE_ME"


class Settings(BaseSettings):
    """Typed application settings shared by all six services."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"

    # PostgreSQL
    database_url: str = "postgresql+psycopg2://cemf_user:password@localhost:5432/cemf"
    test_database_url: str = "postgresql+psycopg2://cemf_user:password@localhost:5432/cemf_test"
    db_pool_size: int = 5  # connections kept open per service
    db_max_overflow: int = 35  # extra connections under load (5 + 35 = 40 = worker threads)

    # JWT
    jwt_secret_key: str = "CHANGE_ME_LONG_RANDOM_SECRET"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480
    bcrypt_rounds: int = 12  # cost factor; tests lower it to stay fast

    # Service-to-service authentication
    internal_service_key: str = "CHANGE_ME_INTERNAL_SERVICE_KEY"

    # Inter-service base URLs
    club_service_url: str = "http://127.0.0.1:8001"
    event_service_url: str = "http://127.0.0.1:8002"
    registration_service_url: str = "http://127.0.0.1:8003"
    attendance_service_url: str = "http://127.0.0.1:8004"
    feedback_service_url: str = "http://127.0.0.1:8005"
    resource_service_url: str = "http://127.0.0.1:8006"
    service_timeout_seconds: float = 2.5

    # Browser access
    cors_origins: str = "http://localhost:5500,http://127.0.0.1:5500"
    # Where the web pages are served; printed on certificates for verification
    frontend_url: str = "http://localhost:5500"

    # File storage
    storage_dir: str = "./storage"
    max_upload_mb: int = 5
    allowed_upload_types: str = "image/png,image/jpeg,application/pdf"

    # Attendance & certificates
    checkin_opens_minutes_before: int = 60  # organisers may open check-in this early
    certificate_max_late_minutes: int = 30  # attendance threshold for a certificate
    certificate_utc_offset_hours: float = 3  # dates on certificates (Saudi Arabia: UTC+3)

    # Email (certificates). EMAIL_BACKEND: auto | smtp | console | memory
    email_backend: str = "auto"  # auto = smtp if SMTP_HOST is set, otherwise console
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True  # STARTTLS (port 587)
    smtp_use_ssl: bool = False  # implicit TLS (port 465)
    smtp_from: str = "CEMF Certificates <no-reply@example.edu>"
    smtp_timeout: float = 10.0

    # Seed data
    seed_default_password: str = "CHANGE_ME_Seed_Password_123"

    @property
    def cors_origin_list(self) -> list[str]:
        """Return CORS origins as a list."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_upload_type_list(self) -> list[str]:
        """Return allowed upload MIME types as a list."""
        return [t.strip() for t in self.allowed_upload_types.split(",") if t.strip()]

    @property
    def storage_path(self) -> Path:
        """Return the absolute storage directory (relative paths resolve from the project root)."""
        path = Path(self.storage_dir)
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    @property
    def is_production(self) -> bool:
        """Return True when running in production mode."""
        return self.app_env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance (call `get_settings.cache_clear()` to reload)."""
    return Settings()
