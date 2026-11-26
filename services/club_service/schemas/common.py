"""Reusable schema building blocks."""

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class ORMModel(BaseModel):
    """Base for response models read from SQLAlchemy objects."""

    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    """A page of results with pagination metadata."""

    items: list[T]
    total: int
    limit: int
    offset: int


class MessageOut(BaseModel):
    """Simple message response."""

    detail: str
