"""Common error model of the API contract: {code, message, details[]}."""

import logging
from enum import StrEnum
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy.exc import DataError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Match

logger = logging.getLogger(__name__)

POOL_RETRY_AFTER_SECONDS = 1


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "validation_error"
    UNAUTHORIZED = "unauthorized"
    INVALID_CREDENTIALS = "invalid_credentials"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    CONFLICT = "conflict"
    RATE_LIMITED = "rate_limited"
    PAYLOAD_TOO_LARGE = "payload_too_large"
    INSUFFICIENT_EXERCISES = "insufficient_exercises"
    INSUFFICIENT_FOODS = "insufficient_foods"
    INVALID_SWAP = "invalid_swap"
    INSUFFICIENT_DATA = "insufficient_data"
    AI_UNAVAILABLE = "ai_unavailable"
    SERVICE_UNAVAILABLE = "service_unavailable"
    INTERNAL_ERROR = "internal_error"


_CODE_BY_STATUS = {
    401: ErrorCode.UNAUTHORIZED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    409: ErrorCode.CONFLICT,
    413: ErrorCode.PAYLOAD_TOO_LARGE,
    422: ErrorCode.VALIDATION_ERROR,
    429: ErrorCode.RATE_LIMITED,
}


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="allow")

    # `field` is a string in the contract: a detail that names no field (a value the
    # database refuses, api-rules.md "Conventions") leaves it out instead of sending null
    field: str | SkipJsonSchema[None] = Field(default=None, exclude_if=lambda value: value is None)
    code: str
    message: str


class Error(BaseModel):
    """Contract `Error` schema; documents error responses in the generated OpenAPI."""

    code: ErrorCode
    message: str
    details: list[ErrorDetail]


# Routes with parameters or a body pass this as `responses=`, otherwise FastAPI
# documents its own HTTPValidationError instead of the contract model.
VALIDATION_ERROR_RESPONSE: dict[int | str, dict[str, Any]] = {
    422: {"model": Error, "description": "Invalid input"},
}


class AppError(Exception):
    """Raised by services; turned into the contract error body."""

    def __init__(
        self,
        status_code: int,
        code: ErrorCode,
        message: str,
        details: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []
        self.headers = headers


def error_body(code: ErrorCode, message: str, details: list[dict[str, Any]] | None = None) -> dict:
    return {"code": code.value, "message": message, "details": details or []}


def _field_path(loc: tuple[Any, ...]) -> str:
    return ".".join(str(part) for part in loc)


async def _app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(exc.code, exc.message, exc.details),
        headers=exc.headers,
    )


async def _validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    details = [
        {"field": _field_path(err["loc"]), "code": err["type"], "message": err["msg"]}
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=error_body(ErrorCode.VALIDATION_ERROR, "Request validation failed", details),
    )


_HTTP_METHODS = ("DELETE", "GET", "HEAD", "PATCH", "POST", "PUT")


def _allowed_methods(request: Request) -> str:
    """Every method some route serves on this path; Starlette lists only the first route's."""
    routes = request.app.router.routes
    return ", ".join(
        method
        for method in _HTTP_METHODS
        if any(
            route.matches({**request.scope, "method": method})[0] == Match.FULL for route in routes
        )
    )


async def _http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if exc.status_code == 400:
        # FastAPI's 400 is a body it could not decode (not UTF-8); invalid input is 422
        return JSONResponse(
            status_code=422,
            content=error_body(
                ErrorCode.VALIDATION_ERROR,
                "Request validation failed",
                [{"field": "body", "code": "json_invalid", "message": "Body is not valid JSON"}],
            ),
        )
    code = _CODE_BY_STATUS.get(exc.status_code, ErrorCode.INTERNAL_ERROR)
    message = exc.detail if isinstance(exc.detail, str) else HTTPStatus(exc.status_code).phrase
    headers = dict(getattr(exc, "headers", None) or {})
    if exc.status_code == 405:
        headers["Allow"] = _allowed_methods(request)
    return JSONResponse(
        status_code=exc.status_code, content=error_body(code, message), headers=headers or None
    )


DATA_ERROR_DETAIL = {"code": "invalid_value", "message": "A value is not accepted by the database"}


def data_error() -> AppError:
    """The 422 of a value the database refuses (SQLSTATE class 22): no `field`, since the
    database does not say which parameter it was (api-rules.md "Conventions")."""
    return AppError(
        422, ErrorCode.VALIDATION_ERROR, "Request validation failed", [dict(DATA_ERROR_DETAIL)]
    )


async def _data_error_handler(request: Request, exc: DataError) -> JSONResponse:
    """api-rules.md "Conventions": a value the database refuses (SQLSTATE class 22) is
    422; the driver message may hold the value, so neither the answer nor the log has it."""
    sqlstate = getattr(exc.orig, "sqlstate", None)
    logger.warning(
        "Database refused a value on %s %s (SQLSTATE %s)",
        request.method,
        request.url.path,
        sqlstate,
    )
    return JSONResponse(
        status_code=422,
        content=error_body(
            ErrorCode.VALIDATION_ERROR, "Request validation failed", [dict(DATA_ERROR_DETAIL)]
        ),
    )


async def _pool_timeout_handler(request: Request, _: PoolTimeoutError) -> JSONResponse:
    """api-rules.md "Conventions": an exhausted pool is 503; one log line, no traceback."""
    logger.warning("Database pool exhausted on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=503,
        content=error_body(ErrorCode.SERVICE_UNAVAILABLE, "Service is busy, try again"),
        headers={"Retry-After": str(POOL_RETRY_AFTER_SECONDS)},
    )


def unhandled_error_response(request: Request) -> JSONResponse:
    """The 500 of an unexpected error; logs it with its traceback."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content=error_body(ErrorCode.INTERNAL_ERROR, "Internal server error"),
    )


def register_error_handlers(app: FastAPI) -> None:
    # Unexpected errors are answered by UnhandledErrorMiddleware (core/middleware.py)
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(DataError, _data_error_handler)
    app.add_exception_handler(PoolTimeoutError, _pool_timeout_handler)
