from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class APIResponse(BaseModel, Generic[T]):
    """Standardized API response envelope."""

    success: bool = True
    data: T | None = None
    message: str | None = None


class APIErrorResponse(BaseModel):
    """Standardized error envelope."""

    success: bool = False
    error: str
    details: Any | None = None
