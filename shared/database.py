"""SQLAlchemy helpers: one declarative base and session factory per service schema.

Every table a service defines is created inside that service's own PostgreSQL
schema (e.g. ``club_svc.users``), so services can never accidentally share or
join each other's tables.
"""

from collections.abc import AsyncIterator
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, Engine, MetaData, create_engine, inspect, text
from sqlalchemy.schema import AddConstraint, CreateColumn, CreateIndex, DropConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from shared.config import get_settings

# Consistent constraint names make database errors easy to recognise in code.
NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    """Return the current timezone-aware UTC time."""
    return datetime.now(timezone.utc)


class TimestampMixin:
    """Adds `created_at` / `updated_at` columns maintained automatically."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class ServiceDatabase:
    """Owns the declarative base, engine and sessions for one service schema."""

    def __init__(
        self,
        schema: str,
        extensions: tuple[str, ...] = (),
        replace_constraints: tuple[str, ...] = (),
    ) -> None:
        """Create a database helper bound to `schema` (engine is created lazily).

        `extensions` are PostgreSQL extensions the schema needs (e.g. ``btree_gist``);
        they are created once per database by `create_schema_and_tables`.
        `replace_constraints` names table constraints (full names, e.g.
        ``ck_resources_quantity_positive``) that were added or changed after the table
        was created (e.g. an exclusion constraint's condition); they are
        dropped and re-created from the model each time.
        """
        self.schema = schema
        self.extensions = extensions
        self.replace_constraints = replace_constraints
        schema_metadata = MetaData(schema=schema, naming_convention=NAMING_CONVENTION)

        class Base(DeclarativeBase):
            """Declarative base whose tables all live in this service's schema."""

            metadata = schema_metadata

        self.Base = Base
        self._engine: Engine | None = None
        self._session_factory: sessionmaker[Session] | None = None

    @property
    def engine(self) -> Engine:
        """Return the SQLAlchemy engine, creating it on first use."""
        if self._engine is None:
            self.bind(get_settings().database_url)
        assert self._engine is not None
        return self._engine

    def bind(self, url: str) -> None:
        """(Re)bind this service to a database URL, e.g. the test database."""
        if self._engine is not None:
            self._engine.dispose()
        settings = get_settings()
        self._engine = create_engine(
            url,
            pool_pre_ping=True,
            # Keep pool_size + max_overflow >= FastAPI's 40 worker threads, so a request
            # never waits for a connection while a thread is free.
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            future=True,
        )
        self._session_factory = sessionmaker(
            bind=self._engine, autoflush=False, expire_on_commit=False
        )

    def session(self) -> Session:
        """Open a new session (caller is responsible for closing it)."""
        if self._session_factory is None:
            _ = self.engine
        assert self._session_factory is not None
        return self._session_factory()

    async def get_db(self) -> AsyncIterator[Session]:
        """FastAPI dependency that yields a session and always closes it.

        It is deliberately *async*: FastAPI runs the clean-up of a sync dependency on a
        worker thread. Under a burst every worker thread can be busy waiting for a
        database connection, so finished requests could not return theirs - a
        deadlock that ended only at the 30 s pool timeout (found by the 100-user load
        test). An async dependency cleans up on the event loop, which is always free.
        The endpoints themselves still run in worker threads as before.
        """
        db = self.session()
        try:
            yield db
        finally:
            db.close()

    def create_schema_and_tables(self) -> list[str]:
        """Create the schema, any missing tables and any missing columns.

        Safe to run repeatedly and never deletes data: columns added to a model
        after its table was created are added with ``ALTER TABLE ... ADD COLUMN``
        (new NOT NULL columns must have a ``server_default`` for existing rows).
        Indexes added to a model later are created, the CHECK constraints of enum
        columns are re-created so newly added enum values are accepted, and the
        constraints named in `replace_constraints` are re-created, and columns that became
        optional drop NOT NULL. Renamed or removed columns are not handled. Returns the
        columns added.
        """
        with self.engine.begin() as conn:
            for extension in self.extensions:
                conn.execute(text(f'CREATE EXTENSION IF NOT EXISTS "{extension}"'))
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"'))
        self.Base.metadata.create_all(self.engine)
        added = self._add_missing_columns()
        self._relax_not_null()
        self._sync_constraints_and_indexes()
        return added

    def _relax_not_null(self) -> None:
        """Columns that became optional in a model (e.g. an online event's capacity) drop
        their NOT NULL constraint. The reverse is never done automatically."""
        inspector = inspect(self.engine)
        with self.engine.begin() as conn:
            for table in self.Base.metadata.sorted_tables:
                existing = {
                    c["name"]: c for c in inspector.get_columns(table.name, schema=self.schema)
                }
                for column in table.columns:
                    db_column = existing.get(column.name)
                    if db_column and column.nullable and not db_column["nullable"]:
                        conn.execute(
                            text(
                                f'ALTER TABLE "{self.schema}"."{table.name}" '
                                f'ALTER COLUMN "{column.name}" DROP NOT NULL'
                            )
                        )

    def _sync_constraints_and_indexes(self) -> None:
        """Bring constraints and indexes of existing tables in line with the models."""
        with self.engine.begin() as conn:
            for table in self.Base.metadata.sorted_tables:
                for constraint in table.constraints:
                    enum_check = isinstance(constraint, CheckConstraint) and getattr(
                        constraint, "_type_bound", False
                    )
                    if enum_check or constraint.name in self.replace_constraints:
                        conn.execute(DropConstraint(constraint, if_exists=True))
                        conn.execute(AddConstraint(constraint))
                for index in table.indexes:
                    conn.execute(CreateIndex(index, if_not_exists=True))

    def _add_missing_columns(self) -> list[str]:
        """Add model columns that are missing from existing tables."""
        added: list[str] = []
        inspector = inspect(self.engine)
        with self.engine.begin() as conn:
            for table in self.Base.metadata.sorted_tables:
                existing = {
                    c["name"] for c in inspector.get_columns(table.name, schema=self.schema)
                }
                new_columns = {c.name for c in table.columns if c.name not in existing}
                for column in table.columns:
                    if column.name not in new_columns:
                        continue
                    ddl = CreateColumn(column).compile(dialect=self.engine.dialect)
                    conn.execute(
                        text(f'ALTER TABLE "{self.schema}"."{table.name}" ADD COLUMN {ddl}')
                    )
                    added.append(f"{table.name}.{column.name}")
                if not new_columns:
                    continue
                # foreign keys and indexes that involve a new column (e.g. clubs.college_id)
                for fk in table.foreign_key_constraints:
                    if new_columns & {c.name for c in fk.columns}:
                        conn.execute(AddConstraint(fk))
                for index in table.indexes:
                    if new_columns & {c.name for c in index.columns}:
                        conn.execute(CreateIndex(index))
        return added

    def drop_schema(self) -> None:
        """Drop the whole schema and everything in it. Destroys data!"""
        with self.engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE'))
