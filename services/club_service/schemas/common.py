"""Reusable schema building blocks (re-exported from the shared library)."""

from pydantic import BaseModel

from shared.schemas import ORMModel, Page

__all__ = ["MessageOut", "ORMModel", "Page"]


class MessageOut(BaseModel):
    """Simple message response."""

    detail: str
