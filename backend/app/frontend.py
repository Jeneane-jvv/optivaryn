"""Serves the built Angular application from the API's own origin.

Registered after the API routers, so it only answers paths no API route claims.
Existing files in the build folder are served as they are; any other path that is
not under /api gets index.html, so the Angular router can handle deep links such
as /history/<id>. Unknown /api paths keep the API's JSON 404.
"""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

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
    root = build_dir.resolve()
    index = root / "index.html"
    router = APIRouter(include_in_schema=False)

    @router.get("/{path:path}")
    def serve(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise ApiError(404, "NOT_FOUND", "Resource not found.")
        target = (root / path).resolve()
        # Only files inside the build folder; anything else (including ../ attempts) gets the app shell.
        if path and target.is_relative_to(root) and target.is_file():
            return _file(target)
        if path == DEMO_FILE:
            raise ApiError(404, "NOT_FOUND", "Demonstration video not found.")
        return _file(index)

    return router


def _file(path: Path) -> FileResponse:
    headers = dict(_PAGE_HEADERS)
    if path.name in _REVALIDATE:
        headers["Cache-Control"] = "no-cache"
    media_type = "video/mp4" if path.name == DEMO_FILE else None
    return FileResponse(path, headers=headers, media_type=media_type)
