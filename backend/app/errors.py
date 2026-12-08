"""Consistent API errors: {"error": {"code": ..., "message": ...}} (spec 3.7.2).

ApiError subclasses Starlette's HTTPException on purpose: FastAPI re-raises
HTTPException unchanged when it occurs while reading a request body, so a
size-limit error raised mid-upload still reaches the client as a 413.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("optivaryn")

_STATUS_CODES = {
    400: "BAD_REQUEST",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_FORMAT",
    422: "VALIDATION_ERROR",
    503: "SERVICE_UNAVAILABLE",
}


# Sent on every API response, including errors produced outside the routers
# (request-guard rejections, unhandled exceptions).
API_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    # API responses (JSON, stored images) are never meant to be rendered as a page.
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


class ApiError(StarletteHTTPException):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(status_code=status_code, detail=message)
        self.code = code
        self.message = message


def error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
        headers=API_SECURITY_HEADERS,
    )


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    if isinstance(exc, ApiError):
        return error_response(exc.status_code, exc.code, exc.message)
    code = _STATUS_CODES.get(exc.status_code, "HTTP_ERROR")
    message = "Resource not found." if exc.status_code == 404 else "The request could not be completed."
    return error_response(exc.status_code, code, message)


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    fields: set[str] = set()
    rules: set[str] = set()
    for err in exc.errors():
        field = ".".join(str(part) for part in err["loc"] if part != "body")
        if field:
            fields.add(field)
        elif err.get("type") == "value_error":  # model-level rule, e.g. "exactly one source"
            rules.add(str(err["msg"]).removeprefix("Value error, "))
    parts = [f"Invalid or missing value: {', '.join(sorted(fields))}."] if fields else []
    parts += sorted(rules)
    return error_response(422, "VALIDATION_ERROR", " ".join(parts) or "The request body is invalid.")


async def _unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return error_response(500, "INTERNAL_ERROR", "An unexpected error occurred.")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unhandled_error)
