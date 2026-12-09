"""Optivaryn API application.

Run locally (from backend/), bound to localhost only:
    .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000

If the Angular production build exists (frontend/dist/optivaryn/browser), it is
served from the same origin; otherwise only the API is available.
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from PIL import Image

from .config import MODEL_SHA256, Settings, load_settings
from .db import connect, init_db
from .detection import load_detector
from .errors import register_error_handlers
from .frontend import frontend_router
from .media import run_startup_cleanup
from .routers import experiments, health, integrity, media
from .storage_permissions import restrict_data_directory
from .web import RequestGuard, UploadGate

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    # Align Pillow's own decompression-bomb guard with our pixel limit.
    Image.MAX_IMAGE_PIXELS = settings.max_pixels

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        # Uploaded images and the database are private: only the account running
        # Optivaryn may open the data directory (also tightens an existing one).
        restrict_data_directory(settings.data_dir)
        init_db(settings.db_path)
        settings.media_dir.mkdir(parents=True, exist_ok=True)
        conn = connect(settings.db_path)
        try:
            run_startup_cleanup(conn, settings)
        finally:
            conn.close()
        app.state.detector = load_detector(settings.model_path, MODEL_SHA256, settings.confidence_threshold)
        yield

    # No Swagger UI / ReDoc pages: they load third-party scripts from a CDN onto this
    # origin. The OpenAPI schema stays available under /api, with the API headers.
    app = FastAPI(
        title="Optivaryn API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.state.detector = None  # loaded at startup (lifespan)
    app.state.upload_gate = UploadGate(settings.max_pending_uploads, settings.busy_timeout_seconds)
    register_error_handlers(app)
    app.add_middleware(RequestGuard, settings=settings)
    for router in (health.router, media.router, experiments.router, integrity.router):
        app.include_router(router)
    if settings.frontend_dir is not None and (settings.frontend_dir / "index.html").is_file():
        root = settings.frontend_dir.resolve()
        for private_dir in (settings.data_dir, settings.models_dir):
            private = private_dir.resolve()
            if private.is_relative_to(root) or root.is_relative_to(private):
                raise ValueError("Frontend build and private storage directories must not overlap")
        # Last: only paths the API does not claim. Build assets must be trusted.
        app.include_router(frontend_router(root))
    return app


app = create_app()
