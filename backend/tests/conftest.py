"""Shared fixtures. Every test gets its own temporary data directory and app.

Test images are generated in code, so no third-party media is used.
Tests marked by the `model_client` / `model_settings` fixtures run the real
YOLOX-S model from backend/models (downloaded, never committed).
"""

import io
import struct
import zlib
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import MODEL_FILE, Settings
from app.main import create_app

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"

JPEG_HEADERS = {"Content-Type": "image/jpeg"}
PNG_HEADERS = {"Content-Type": "image/png"}
OCTET_HEADERS = {"Content-Type": "application/octet-stream"}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models")


@pytest.fixture
def client(settings: Settings):
    with TestClient(create_app(settings), base_url="http://localhost") as test_client:
        yield test_client


@pytest.fixture
def model_settings(settings: Settings) -> Settings:
    if not (MODELS_DIR / MODEL_FILE).is_file():
        pytest.skip("Model not downloaded: run `python -m scripts.download_model` in backend/")
    return replace(settings, models_dir=MODELS_DIR)


@pytest.fixture
def model_client(model_settings: Settings):
    with TestClient(create_app(model_settings), base_url="http://localhost") as test_client:
        yield test_client


# A drawn stop sign: an object the COCO-trained model knows, at a known position.
STOP_SIGN_BOX = (461.4, 181.4, 738.6, 458.6)  # octagon extent: centre (600, 320), radius 150


def stop_sign_bgr(width: int = 960, height: int = 640) -> np.ndarray:
    cx, cy, radius = 600, 320, 150
    image = np.full((height, width, 3), (170, 160, 150), np.uint8)
    cv2.rectangle(image, (0, int(height * 0.75)), (width, height), (90, 110, 120), -1)
    cv2.rectangle(image, (cx - 12, cy + radius), (cx + 12, height), (120, 120, 120), -1)

    def octagon(r: float) -> np.ndarray:
        angles = np.pi / 8 + np.arange(8) * np.pi / 4
        return np.stack([cx + r * np.cos(angles), cy + r * np.sin(angles)], axis=1).astype(np.int32)

    cv2.fillPoly(image, [octagon(radius)], (255, 255, 255))
    cv2.fillPoly(image, [octagon(radius * 0.9)], (30, 30, 200))
    cv2.putText(image, "STOP", (cx - 118, cy + 32), cv2.FONT_HERSHEY_DUPLEX, 3.0, (255, 255, 255), 8, cv2.LINE_AA)
    return image


def stop_sign_jpeg(exif_orientation: int | None = None) -> bytes:
    """The stop sign as a JPEG. With orientation 6, pixels are stored rotated and EXIF says how to display them."""
    upright = Image.fromarray(cv2.cvtColor(stop_sign_bgr(), cv2.COLOR_BGR2RGB))
    exif = Image.Exif()
    if exif_orientation == 6:
        upright = upright.transpose(Image.Transpose.ROTATE_90)  # displaying needs a 90° clockwise turn
        exif[0x0112] = 6
    buffer = io.BytesIO()
    upright.save(buffer, format="JPEG", quality=95, exif=exif.tobytes())
    return buffer.getvalue()


def box_iou(a, b) -> float:
    inter = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def make_jpeg(width: int = 64, height: int = 48, exif: Image.Exif | None = None) -> bytes:
    image = Image.new("RGB", (width, height), (40, 120, 200))
    image.paste((230, 80, 30), (0, 0, width // 2, height // 2))  # asymmetric, so rotation is detectable
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95, exif=exif.tobytes() if exif else b"")
    return buffer.getvalue()


def make_png(width: int = 64, height: int = 48) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 200, 120)).save(buffer, format="PNG")
    return buffer.getvalue()


def png_with_declared_size(width: int, height: int) -> bytes:
    """A tiny PNG whose header claims a huge size: a decompression-bomb probe.

    Only the header is valid; any decoder that trusts it would allocate
    width x height x 3 bytes before discovering the data is missing.
    """

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\x00")) + chunk(b"IEND", b"")


def upload(client: TestClient, data: bytes, filename: str | None = "photo.jpg", headers=JPEG_HEADERS):
    params = {"filename": filename} if filename is not None else None
    return client.post("/api/media", content=data, headers=headers, params=params)


def media_files(settings: Settings) -> list[str]:
    return sorted(p.name for p in settings.media_dir.iterdir()) if settings.media_dir.exists() else []
