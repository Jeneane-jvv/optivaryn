"""Serves the built Angular application from the API's own origin.

Registered after the API routers, so it only answers paths no API route claims.
Existing files in the build folder are served as they are; any other path that is
not under /api gets index.html, so the Angular router can handle deep links such
as /history/<id>. Unknown /api paths keep the API's JSON 404.
"""

from pathlib import Path

from fastapi import APIRouter, Request
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from .config import DEMO_FILE
from .errors import ApiError

# Files the browser must revalidate on every load: the entry page, the service
# worker and its manifest. Everything else in the build has a content hash in its
# name or is a static asset.
_REVALIDATE = {
    "index.html", "ngsw.json", "ngsw-worker.js", "safety-worker.js",
    "worker-basic.min.js", "manifest.webmanifest", "icon-licenses.txt", DEMO_FILE,
}

# Content Security Policy: everything (scripts, workers, images, fonts, API calls)
# from this origin only, so no inline or third-party script can run. Inline styles
# are allowed because Angular inserts component <style> elements at runtime; the
# build has critical-CSS inlining switched off, so index.html has no inline script.
_CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"

_PAGE_HEADERS = {
    "Content-Security-Policy": _CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


def frontend_router(build_dir: Path) -> APIRouter:
    # The build directory is trusted deployment configuration, never a request parameter.
    # StaticFiles checks resolved paths against this directory, including index.html.
    assets = StaticFiles(directory=build_dir.resolve(), follow_symlink=False)
    router = APIRouter(include_in_schema=False)

    @router.get("/{path:path}")
    async def serve(path: str, request: Request) -> Response:
        if path == "api" or path.startswith("api/"):
            raise ApiError(404, "NOT_FOUND", "Resource not found.")
        # Reject ambiguous/absolute paths consistently on Windows and POSIX.
        if (path.startswith("/") or "\\" in path or ":" in path or "\x00" in path
                or any(part in (".", "..") for part in path.split("/"))):
            raise ApiError(404, "NOT_FOUND", "Resource not found.")
        name = path or "index.html"
        try:
            response = await assets.get_response(name, request.scope)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            if path == DEMO_FILE:
                raise ApiError(404, "NOT_FOUND", "Demonstration video not found.") from None
            name = "index.html"
            response = await assets.get_response(name, request.scope)
        response.headers.update(_PAGE_HEADERS)
        if name in _REVALIDATE:
            response.headers["Cache-Control"] = "no-cache"
        if name == DEMO_FILE:
            response.headers["Content-Type"] = "video/mp4"
        return response

    return router
