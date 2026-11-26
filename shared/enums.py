"""Helpers for storing Python enums in PostgreSQL."""

from enum import StrEnum

from sqlalchemy import Enum as SAEnum


def enum_column_type(enum_cls: type[StrEnum], name: str) -> SAEnum:
    """Store a StrEnum as VARCHAR + CHECK constraint using the enum *values*."""
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=30,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )
