import sqlite3
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from ..config import Settings
from ..db import connect
from ..errors import ApiError
from ..experiments import detect_media
from ..media import get_media, media_path, sanitise_display_name, store_original, validate_image
from ..schemas import DetectionRun, Media
from ..web import UploadGate, get_conn, get_settings, require_content_type, require_detector

router = APIRouter(prefix="/api/media", tags=["media"])

UPLOAD_CONTENT_TYPES = {"image/jpeg", "image/png", "application/octet-stream"}


@router.post("", status_code=201)
async def upload_media(
    request: Request,
    filename: Annotated[str | None, Query(max_length=255)] = None,
) -> Media:
    """Upload one image as the raw request body."""
    require_content_type(request, UPLOAD_CONTENT_TYPES)
    settings: Settings = request.app.state.settings
    gate: UploadGate = request.app.state.upload_gate
    display_name = sanitise_display_name(filename)

    async with gate.admit():
        data = await request.body()

        def validate_and_store() -> dict:
            image = validate_image(data, display_name, settings)
            conn = connect(settings.db_path)
            try:
                return store_original(conn, settings, image, display_name)
            finally:
                conn.close()

        row = await gate.run_exclusive(validate_and_store)
    return Media(**row)


@router.post("/{media_id}/detections")
async def detect(media_id: UUID, request: Request) -> DetectionRun:
    """Run detection on stored media. An earlier run with the same model and settings is returned instead."""
    detector = require_detector(request)
    settings: Settings = request.app.state.settings
    gate: UploadGate = request.app.state.upload_gate

    def work() -> dict:
        conn = connect(settings.db_path)
        try:
            return detect_media(conn, settings, detector, media_id.hex)
        finally:
            conn.close()

    async with gate.admit():
        run = await gate.run_exclusive(work)
    return DetectionRun(**run)


@router.get("/{media_id}")
def read_media(media_id: UUID, conn: Annotated[sqlite3.Connection, Depends(get_conn)]) -> Media:
    return Media(**dict(get_media(conn, media_id.hex)))


@router.get("/{media_id}/preview")
async def read_preview(
    media_id: UUID,
    request: Request,
    conn: Annotated[sqlite3.Connection, Depends(get_conn)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    """Metadata-free, orientation-corrected preview. Original bytes are never served here."""
    # A UUID identifies a database record, never an arbitrary filesystem path.
    # A damaged or manipulated row must not redirect the request to another file.
    expected = media_id.hex + ".preview.jpg"

    def validate_preview():
        row = get_media(conn, media_id.hex)
        if row["preview_name"] != expected:
            raise ApiError(404, "NOT_FOUND", "The preview file is missing.")
        root = settings.media_dir.resolve()
        candidate = root / expected
        try:
            path = media_path(settings, expected)
            if path != candidate or not path.is_file() or candidate.is_symlink():
                raise ValueError("Invalid preview path")
        except (ValueError, OSError, RuntimeError):
            raise ApiError(404, "NOT_FOUND", "The preview file is missing.") from None
        return root

    root = await run_in_threadpool(validate_preview)
    # Do not mount the media directory: only the validated preview filename is
    # passed to the framework's containment-checked static response handler.
    assets = StaticFiles(directory=root, follow_symlink=False, check_dir=False)
    try:
        response = await assets.get_response(expected, request.scope)
    except HTTPException as exc:
        if exc.status_code == 404:
            raise ApiError(404, "NOT_FOUND", "The preview file is missing.") from None
        raise
    if response.status_code in (200, 206):
        response.headers["Content-Type"] = "image/jpeg"
    return response
