"""init_db adds columns that were added to a model after its table existed."""

from sqlalchemy import ForeignKey, Integer, String, inspect, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from shared.config import get_settings
from shared.database import ServiceDatabase


def test_missing_columns_are_added_and_existing_rows_keep_their_data():
    db = ServiceDatabase("upgrade_test_svc")
    db.bind(get_settings().database_url)
    db.drop_schema()
    try:
        # the "old" table, created by an earlier version of the code, with one row
        with db.engine.begin() as conn:
            conn.execute(text('CREATE SCHEMA "upgrade_test_svc"'))
            conn.execute(
                text(
                    'CREATE TABLE "upgrade_test_svc".things '
                    "(id SERIAL PRIMARY KEY, name VARCHAR(50) NOT NULL)"
                )
            )
            conn.execute(text("INSERT INTO \"upgrade_test_svc\".things (name) VALUES ('kept')"))

        class Thing(db.Base):  # the "new" model with two extra columns
            __tablename__ = "things"
            id: Mapped[int] = mapped_column(Integer, primary_key=True)
            name: Mapped[str] = mapped_column(String(50))
            college: Mapped[str] = mapped_column(String(150), server_default="")
            achievements: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))

        added = db.create_schema_and_tables()
        assert sorted(added) == ["things.achievements", "things.college"]

        with db.engine.connect() as conn:
            row = conn.execute(
                text('SELECT name, college, achievements FROM "upgrade_test_svc".things')
            ).one()
        assert row.name == "kept" and row.college == "" and row.achievements == []
        assert db.create_schema_and_tables() == []  # running again changes nothing
    finally:
        db.drop_schema()


def test_new_foreign_key_column_gets_its_constraint_and_index():
    db = ServiceDatabase("upgrade_fk_test_svc")
    db.bind(get_settings().database_url)
    db.drop_schema()
    try:
        with db.engine.begin() as conn:
            conn.execute(text('CREATE SCHEMA "upgrade_fk_test_svc"'))
            conn.execute(text('CREATE TABLE "upgrade_fk_test_svc".clubs (id SERIAL PRIMARY KEY)'))
            conn.execute(text('INSERT INTO "upgrade_fk_test_svc".clubs DEFAULT VALUES'))

        class College(db.Base):  # a new table
            __tablename__ = "colleges"
            id: Mapped[int] = mapped_column(Integer, primary_key=True)

        class Club(db.Base):  # existing table with a new foreign-key column
            __tablename__ = "clubs"
            id: Mapped[int] = mapped_column(Integer, primary_key=True)
            college_id: Mapped[int | None] = mapped_column(
                ForeignKey("upgrade_fk_test_svc.colleges.id", ondelete="SET NULL"),
                nullable=True,
                index=True,
            )

        assert db.create_schema_and_tables() == ["clubs.college_id"]
        inspector = inspect(db.engine)
        fks = inspector.get_foreign_keys("clubs", schema="upgrade_fk_test_svc")
        assert [(fk["constrained_columns"], fk["referred_table"]) for fk in fks] == [
            (["college_id"], "colleges")
        ]
        indexes = inspector.get_indexes("clubs", schema="upgrade_fk_test_svc")
        assert any(ix["column_names"] == ["college_id"] for ix in indexes)
        assert db.create_schema_and_tables() == []
    finally:
        db.drop_schema()
