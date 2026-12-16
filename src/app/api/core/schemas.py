"""Base response schemas for the API layer."""

from pydantic import BaseModel


class ApiResponse[T](BaseModel):
    """Standard success response wrapper."""

    status: str = "ok"
    data: T


class ErrorResponse(BaseModel):
    """Standard error response."""

    error: str
    detail: str | None = None
