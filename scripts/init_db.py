"""Create every service schema and its tables in the `cemf` database.

Usage (from the project root, virtual environment active):
    python -m scripts.init_db            # safe to re-run: only creates what is missing
    python -m scripts.init_db --reset    # DROPS all service schemas first (asks to confirm)

Each service's tables are created only inside that service's own schema.
Services that have no models yet just get an empty schema.

Re-running also adds columns that were added to a model after its table was
created (existing rows keep their data). Renamed or removed columns are not
handled; for those, use --reset during development (local data is lost).
It also analyses the sentiment of stored feedback comments that have none yet.
"""

import argparse
import importlib
import sys
from types import ModuleType

from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from shared.config import PLACEHOLDER_PREFIX, SERVICE_SCHEMAS, get_settings
from shared.database import ServiceDatabase


def load_service_database(service: str) -> ServiceDatabase | None:
    """Import a service's database + models modules; None if the service has none yet."""
    module_name = f"services.{service}.database"
    try:
        module: ModuleType = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:
            return None
        raise
    importlib.import_module(f"services.{service}.models")  # registers all tables
    return module.db


def backfill_feedback_sentiment(service_db: ServiceDatabase) -> None:
    """Give a sentiment to stored feedback comments that have none yet (safe to re-run)."""
    from services.feedback_service.services.surveys import backfill_sentiment

    with service_db.session() as session:
        analysed = backfill_sentiment(session)
    if analysed:
        print(f"     + analysed the sentiment of {analysed} existing feedback comment(s)")


def confirm_reset() -> bool:
    """Ask the user to type RESET before destroying data."""
    print("WARNING: this deletes ALL CEMF data in:", get_settings().database_url.split("@")[-1])
    return input("Type RESET to continue: ").strip() == "RESET"


def main() -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description="Create CEMF service schemas and tables.")
    parser.add_argument("--reset", action="store_true", help="drop all service schemas first")
    parser.add_argument("--yes", action="store_true", help="skip the --reset confirmation")
    args = parser.parse_args()

    settings = get_settings()
    if PLACEHOLDER_PREFIX in settings.database_url:
        print("DATABASE_URL still contains a CHANGE_ME placeholder. Edit your .env file first.")
        return 1
    if args.reset and settings.is_production:
        print("Refusing to --reset while APP_ENV=production.")
        return 1
    if args.reset and not args.yes and not confirm_reset():
        print("Cancelled.")
        return 1

    try:
        engine = create_engine(settings.database_url)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        print("Could not connect to PostgreSQL. Check DATABASE_URL in .env and that")
        print("PostgreSQL is running.\nDetails:", str(exc.orig).strip())
        return 1

    for service, schema in SERVICE_SCHEMAS.items():
        service_db = load_service_database(service)
        if args.reset:
            with engine.begin() as conn:
                conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        if service_db is None:
            with engine.begin() as conn:
                conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
            print(f"[ok] {schema:<17} schema ready (no tables yet)")
            continue
        added = service_db.create_schema_and_tables()
        tables = ", ".join(t.name for t in service_db.Base.metadata.sorted_tables)
        print(f"[ok] {schema:<17} {tables}")
        for column in added:
            print(f"     + added column {column} (existing rows keep their data)")
        if service == "feedback_service":
            backfill_feedback_sentiment(service_db)

    print("Database is ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
