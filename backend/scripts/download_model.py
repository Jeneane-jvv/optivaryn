"""Download the YOLOX-S ONNX model from its pinned source and verify its SHA-256.

Source: OpenCV Zoo (https://huggingface.co/opencv/object_detection_yolox),
licensed Apache-2.0 per that repository's README and LICENSE. The weights are
not redistributed with Optivaryn; this script fetches them from upstream.

Usage (from backend/):  .venv/bin/python -m scripts.download_model
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

from app.config import MODEL_SHA256, MODEL_URL, load_settings

CHUNK_SIZE = 1024 * 1024


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(target: Path) -> None:
    partial = target.with_suffix(".part")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(MODEL_URL, timeout=60) as response, partial.open("wb") as out:
            for chunk in iter(lambda: response.read(CHUNK_SIZE), b""):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != MODEL_SHA256:
            raise ValueError(f"SHA-256 mismatch: expected {MODEL_SHA256}, got {digest.hexdigest()}")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def print_signature(path: Path) -> None:
    import onnxruntime as ort

    session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    print(f"onnxruntime {ort.__version__}, providers: {session.get_providers()}")
    for tensor in session.get_inputs():
        print(f"input  name={tensor.name} shape={tensor.shape} type={tensor.type}")
    for tensor in session.get_outputs():
        print(f"output name={tensor.name} shape={tensor.shape} type={tensor.type}")


def main() -> int:
    target = load_settings().model_path
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and sha256_of(target) == MODEL_SHA256:
        print(f"Model already present and verified: {target.name}")
    else:
        print(f"Downloading {MODEL_URL}")
        download(target)
        print(f"Downloaded and verified: {target.name}")
    print(f"sha256 {MODEL_SHA256}")
    print_signature(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
