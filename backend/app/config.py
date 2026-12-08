"""Application settings: limits, paths and model identity.

Paths (data, models, built frontend), allowed hosts and allowed origins can be overridden with OPTIVARYN_* environment
variables. Tests construct Settings directly to use temporary directories.
"""

import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEMO_FILE = "optivaryn-demo.mp4"

# Model source: OpenCV Zoo YOLOX-S, pinned revision and checksum.
MODEL_REPO = "opencv/object_detection_yolox"
MODEL_REVISION = "78c368f74ce73ee28fc7a1be418a598c71b58b52"
MODEL_FILE = "object_detection_yolox_2022nov.onnx"
MODEL_SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
MODEL_URL = f"https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{MODEL_FILE}"

DEFAULT_CONFIDENCE_THRESHOLD = 0.25

MB = 1024 * 1024


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    models_dir: Path
    # Built Angular application served from the API's origin. None: API only.
    frontend_dir: Path | None = None
    max_upload_bytes: int = 10 * MB
    max_json_bytes: int = 64 * 1024
    min_dimension: int = 32
    max_dimension: int = 6000
    max_pixels: int = 36_000_000
    preview_max_edge: int = 2048
    preview_jpeg_quality: int = 90
    retention_hours: float = 24.0
    orphan_grace_seconds: float = 3600.0
    max_pending_uploads: int = 4
    busy_timeout_seconds: float = 60.0
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1")
    # Origins (other than the API's own) allowed to make state-changing requests:
    # the Angular development server, whose proxy forwards the browser's Origin.
    allowed_origins: tuple[str, ...] = ("http://localhost:4200", "http://127.0.0.1:4200")

    def __post_init__(self) -> None:
        if not 0.0 < self.confidence_threshold <= 1.0:
            raise ValueError("Confidence threshold must be greater than 0 and at most 1")

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "optivaryn.db"

    @property
    def model_path(self) -> Path:
        return self.models_dir / MODEL_FILE


def load_settings() -> Settings:
    env = os.environ
    hosts = env.get("OPTIVARYN_ALLOWED_HOSTS")
    origins = env.get("OPTIVARYN_ALLOWED_ORIGINS")
    return Settings(
        data_dir=Path(env.get("OPTIVARYN_DATA_DIR", BACKEND_DIR / "data")),
        models_dir=Path(env.get("OPTIVARYN_MODELS_DIR", BACKEND_DIR / "models")),
        frontend_dir=Path(env.get("OPTIVARYN_FRONTEND_DIR", BACKEND_DIR.parent / "frontend" / "dist" / "optivaryn" / "browser")),
        confidence_threshold=float(env.get("OPTIVARYN_CONFIDENCE_THRESHOLD", str(DEFAULT_CONFIDENCE_THRESHOLD))),
        allowed_hosts=_split(hosts) if hosts else Settings.allowed_hosts,
        allowed_origins=_split(origins) if origins else Settings.allowed_origins,
    )


def _split(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())
