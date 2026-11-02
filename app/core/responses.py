from pydantic import BaseModel
from typing import Optional, Generic, TypeVar, Any

T = TypeVar("T")


class APIResponse(BaseModel, Generic[T]):
    """Standardized API response envelope."""
    success: bool = True
    data: Optional[T] = None
    message: Optional[str] = None


class APIErrorResponse(BaseModel):
    """Standardized error envelope."""
    success: bool = False
    error: str
    details: Optional[Any] = None
