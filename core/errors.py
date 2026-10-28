"""Uniform error envelope. Every 4xx/5xx response uses this shape."""

from typing import Any

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.requests import Request


class ErrorDetail(BaseModel):
    code: str  # machine-readable snake_case, e.g. "order_not_found"
    message: str  # human-readable
    field: str | None = None
    meta: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class AppError(Exception):
    """Domain/HTTP failure rendered as the envelope — never nested."""

    status_code: int
    code: str
    message: str
    field: str | None
    meta: dict[str, Any] | None

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        field: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.field = field
        self.meta = meta


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """Render an AppError exception as a structured JSON error response.

    :param request: Incoming Starlette/FastAPI request.
    :param exc: Raised application domain error instance.
    :return: Formatted JSONResponse containing error envelope.
    """
    _ = request
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(
            error=ErrorDetail(code=exc.code, message=exc.message, field=exc.field, meta=exc.meta)
        ).model_dump(),
    )


def _loc(loc: tuple[Any, ...]) -> str:
    """Format validation error location tuple as a dot-separated string.

    :param loc: Location path tuple from Pydantic error dictionary.
    :return: Dot-delimited field path string.
    """
    return ".".join(str(part) for part in loc)


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Uniform 422 envelope that never echoes the request.

    FastAPI's default body includes each error's `input`, which for the card
    route is the customer's card number and CVV. We keep only where and why
    (location, rule, message), never what was submitted.

    :param request: Incoming Starlette/FastAPI request.
    :param exc: Pydantic validation error instance.
    :return: Formatted 422 JSONResponse omitting sensitive input values.
    """
    _ = request
    errors = [
        {
            "field": _loc(err.get("loc", ())),
            "type": err.get("type", ""),
            "message": str(err.get("msg", "")).removeprefix("Value error, "),
        }
        for err in exc.errors()
    ]
    # Pydantic messages for our own validators never contain the value, but strip
    # the generic "Value error, " prefix noise and cap the list.
    first = errors[0]["field"] if errors else None
    return JSONResponse(
        status_code=422,
        content=ErrorResponse(
            error=ErrorDetail(
                code="validation_error",
                message="Request validation failed",
                field=first,
                meta={"errors": errors[:20]},
            )
        ).model_dump(),
    )
