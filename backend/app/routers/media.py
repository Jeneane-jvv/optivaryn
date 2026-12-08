import sqlite3
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse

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
def read_preview(
    media_id: UUID,
    conn: Annotated[sqlite3.Connection, Depends(get_conn)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> FileResponse:
    """Metadata-free, orientation-corrected preview. Original bytes are never served here."""
    path = media_path(settings, get_media(conn, media_id.hex)["preview_name"])
    if not path.is_file():
        raise ApiError(404, "NOT_FOUND", "The preview file is missing.")
    return FileResponse(path, media_type="image/jpeg")
