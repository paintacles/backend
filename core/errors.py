"""Uniform error envelope. Every 4xx/5xx response uses this shape."""

from pydantic import BaseModel


class ErrorDetail(BaseModel):
    code: str  # machine-readable snake_case, e.g. "order_not_found"
    message: str  # human-readable
    field: str | None = None
    meta: dict | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
