"""Uniform error envelope. Every 4xx/5xx response uses this shape."""

from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.requests import Request


class ErrorDetail(BaseModel):
    code: str  # machine-readable snake_case, e.g. "order_not_found"
    message: str  # human-readable
    field: str | None = None
    meta: dict | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class AppError(Exception):
    """Domain/HTTP failure rendered as the envelope — never nested."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        field: str | None = None,
        meta: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.field = field
        self.meta = meta


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    _ = request
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(
            error=ErrorDetail(code=exc.code, message=exc.message, field=exc.field, meta=exc.meta)
        ).model_dump(),
    )
