"""HTTP plumbing shared by the routers: request guard, upload gate, dependencies.

RequestGuard runs before routing (spec 3.8):
  - Host allowlist: blocks DNS-rebinding requests to this local-only API.
  - Origin check on state-changing methods: the complete origin (scheme, host
    and port) must be the API's own origin or an explicitly allowed one, and
    Sec-Fetch-Site must not be cross-site. Requests without an Origin header
    (non-browser clients) are not affected; browsers always send one.
  - Body-size limit per route, enforced on the declared Content-Length and on
    the bytes actually received (covers requests without Content-Length).
  - nosniff and no-store headers on every API response, rejections included.
"""

import asyncio
import re
import sqlite3
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import asynccontextmanager
from typing import TypeVar
from urllib.parse import urlsplit

import anyio
from fastapi import Request
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import MB, Settings
from .db import connect
from .detection import Detector
from .errors import API_SECURITY_HEADERS, ApiError, error_response

T = TypeVar("T")

_UPLOAD_PATHS = re.compile(r"^/api/(media|integrity/references/[^/]+/verify)$")
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_DEFAULT_PORTS = {"http": 80, "https": 443}

Origin = tuple[str, str, int]  # (scheme, hostname, port)


def parse_host(value: str) -> tuple[str, int | None] | None:
    """(hostname, port) from a Host header, or None if it is malformed."""
    try:
        parts = urlsplit(f"//{value}")
        port = parts.port
    except ValueError:  # e.g. "[::1", "localhost:abc", port out of range
        return None
    if not parts.hostname or parts.username is not None or parts.path or parts.query or parts.fragment:
        return None
    return parts.hostname, port


def parse_origin(value: str) -> Origin | None:
    """A serialised origin ("scheme://host[:port]") as a comparable tuple, or None if malformed."""
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    if (
        parts.scheme not in _DEFAULT_PORTS
        or not parts.hostname
        or parts.username is not None
        or parts.path
        or parts.query
        or parts.fragment
    ):
        return None
    return parts.scheme, parts.hostname, port or _DEFAULT_PORTS[parts.scheme]


class RequestGuard:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self.allowed_hosts = {h.lower() for h in settings.allowed_hosts}
        self.allowed_origins: set[Origin] = set()
        for value in settings.allowed_origins:
            origin = parse_origin(value)
            if origin is None:
                raise ValueError(f"Invalid allowed origin in configuration: {value!r}")
            self.allowed_origins.add(origin)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Rejections below are error_response objects, which carry the security headers themselves.
        headers = Headers(scope=scope)
        rejection = self._reject(scope, headers)
        if rejection is not None:
            await rejection(scope, receive, send)
            return

        limit = self.settings.max_upload_bytes if _UPLOAD_PATHS.match(scope["path"]) else self.settings.max_json_bytes
        declared = headers.get("content-length")
        if declared is not None:
            if not declared.isdigit():
                await error_response(400, "BAD_REQUEST", "Invalid Content-Length header.")(scope, receive, send)
                return
            if int(declared) > limit:
                await _too_large(limit)(scope, receive, send)
                return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise ApiError(413, "PAYLOAD_TOO_LARGE", _too_large_message(limit))
            return message

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start" and scope["path"].startswith("/api/"):
                response_headers = MutableHeaders(scope=message)
                for name, value in API_SECURITY_HEADERS.items():
                    response_headers[name] = value
            await send(message)

        await self.app(scope, limited_receive, send_with_headers)

    def _reject(self, scope: Scope, headers: Headers):
        host = parse_host(headers.get("host", ""))
        if host is None or host[0] not in self.allowed_hosts:
            return error_response(400, "INVALID_HOST", "Host not allowed.")
        if scope["method"] not in _UNSAFE_METHODS:
            return None
        if headers.get("sec-fetch-site") == "cross-site":
            return _cross_origin_rejected()
        origin_header = headers.get("origin")
        if origin_header is None:
            return None
        if origin_header == "null":  # opaque origin: sandboxed frame, file:// page
            return _cross_origin_rejected()
        origin = parse_origin(origin_header)
        if origin is None:
            return error_response(400, "INVALID_ORIGIN", "Malformed Origin header.")
        scheme = scope["scheme"]
        own_origin = (scheme, host[0], host[1] or _DEFAULT_PORTS.get(scheme, 0))
        if origin != own_origin and origin not in self.allowed_origins:
            return _cross_origin_rejected()
        return None


def _cross_origin_rejected():
    return error_response(403, "CROSS_ORIGIN_REJECTED", "Cross-origin requests are not allowed.")


def _too_large_message(limit: int) -> str:
    size = f"{limit // MB} MB" if limit >= MB else f"{limit // 1024} KB"
    return f"The request body exceeds the {size} limit."


def _too_large(limit: int):
    return error_response(413, "PAYLOAD_TOO_LARGE", _too_large_message(limit))


class UploadGate:
    """Bounds memory and CPU for image work (spec 3.4).

    Every request that leads to heavy image work (upload, detection,
    experiment) must first be admitted. At most `max_pending` such requests may
    be admitted at once, whether buffering, queued or running; further requests
    are refused immediately with 503. The heavy work itself (decoding, storage,
    transformation, inference) runs one task at a time in a worker thread.
    """

    def __init__(self, max_pending: int, busy_timeout_seconds: float) -> None:
        self.max_pending = max_pending
        self.busy_timeout_seconds = busy_timeout_seconds
        self.pending = 0
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def admit(self) -> AsyncGenerator[None]:
        if self.pending >= self.max_pending:
            raise ApiError(503, "SERVER_BUSY", "The server is busy processing other images. Try again shortly.")
        self.pending += 1
        try:
            yield
        finally:
            self.pending -= 1

    async def run_exclusive(self, work: Callable[[], T]) -> T:
        try:
            with anyio.fail_after(self.busy_timeout_seconds):
                await self._lock.acquire()
        except TimeoutError:
            raise ApiError(503, "SERVER_BUSY", "The server is busy processing other images. Try again shortly.") from None
        try:
            return await anyio.to_thread.run_sync(work)
        finally:
            self._lock.release()


def require_content_type(request: Request, allowed: set[str]) -> None:
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type not in allowed:
        raise ApiError(415, "UNSUPPORTED_FORMAT", f"Content-Type must be one of: {', '.join(sorted(allowed))}.")


def require_detector(request: Request) -> Detector:
    detector: Detector | None = request.app.state.detector
    if detector is None:
        raise ApiError(
            503, "MODEL_UNAVAILABLE",
            "The detection model is not available. Check the server log; the model may need to be downloaded.",
        )
    return detector


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_conn(request: Request) -> Generator[sqlite3.Connection]:
    conn = connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()
