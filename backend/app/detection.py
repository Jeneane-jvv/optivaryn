"""YOLOX-S object detection with ONNX Runtime on the CPU (FR04, spec 3.1.2).

The letterbox preprocessing, the grid decoding of raw outputs and the COCO
class list follow the YOLOX reference implementation:
    Copyright (c) Megvii Inc. All rights reserved.
    Licensed under the Apache License, Version 2.0.
    https://github.com/Megvii-BaseDetection/YOLOX
Modifications for Optivaryn: reimplemented with NumPy and OpenCV; confidence
is objectness x best class probability per anchor; class-aware NMS uses
cv2.dnn.NMSBoxes per class; boxes are rescaled to and clipped at the canonical
image, and boxes with no area are dropped.

The exported graph applies the sigmoid. Grid decoding runs once, here.
"""

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from onnxruntime.capi.onnxruntime_pybind11_state import (
    EPFail, Fail, InvalidGraph, InvalidProtobuf, NoSuchFile, NotImplemented as UnsupportedModel, RuntimeException,
)

from .config import DEFAULT_CONFIDENCE_THRESHOLD

logger = logging.getLogger("optivaryn")

MODEL_NAME = "YOLOX-S"
INPUT_SIZE = 640
CONFIDENCE_THRESHOLD = DEFAULT_CONFIDENCE_THRESHOLD
NMS_THRESHOLD = 0.45
PAD_VALUE = 114
STRIDES = (8, 16, 32)

COCO_CLASSES = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog",
    "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella",
    "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
    "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket", "bottle",
    "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch", "potted plant",
    "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone",
    "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors",
    "teddy bear", "hair drier", "toothbrush",
)


@dataclass(frozen=True)
class Detection:
    class_id: int
    label: str
    score: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 in canonical image pixels

    def to_dict(self) -> dict:
        return {"class_id": self.class_id, "label": self.label, "score": self.score, "box": list(self.box)}


@dataclass(frozen=True)
class DetectionResult:
    detections: list[Detection]
    inference_ms: float  # preprocessing + ONNX Runtime + postprocessing, wall clock


class ModelUnavailableError(Exception):
    pass


# --- Pure steps (unit-tested without the model) ------------------------------


def letterbox(bgr: np.ndarray, size: int = INPUT_SIZE) -> tuple[np.ndarray, float]:
    """Scale to fit size x size keeping the aspect ratio, place top-left, pad with 114.

    Returns the model input tensor (1, 3, size, size) float32 BGR 0-255, and the scale r.
    """
    height, width = bgr.shape[:2]
    r = min(size / height, size / width)
    new_w, new_h = int(width * r), int(height * r)
    padded = np.full((size, size, 3), PAD_VALUE, dtype=np.uint8)
    padded[:new_h, :new_w] = cv2.resize(bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    tensor = padded.transpose(2, 0, 1)[np.newaxis].astype(np.float32)
    return np.ascontiguousarray(tensor), r


def _grids(size: int) -> tuple[np.ndarray, np.ndarray]:
    """Cell coordinates and stride for each of the 8400 anchors, in output order."""
    grids, strides = [], []
    for stride in STRIDES:
        cells = size // stride
        xs, ys = np.meshgrid(np.arange(cells), np.arange(cells))
        grids.append(np.stack((xs, ys), axis=2).reshape(-1, 2))
        strides.append(np.full((cells * cells, 1), stride))
    return np.concatenate(grids).astype(np.float32), np.concatenate(strides).astype(np.float32)


def decode(raw: np.ndarray, size: int = INPUT_SIZE) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Raw (N, 85) output -> boxes x1y1x2y2 in letterbox pixels, confidences, class ids."""
    grid, stride = _grids(size)
    centres = (raw[:, 0:2] + grid) * stride
    sizes = np.exp(raw[:, 2:4]) * stride
    boxes = np.concatenate((centres - sizes / 2, centres + sizes / 2), axis=1)
    class_probs = raw[:, 5:]
    class_ids = class_probs.argmax(axis=1)
    confidences = raw[:, 4] * class_probs[np.arange(len(raw)), class_ids]
    return boxes, confidences, class_ids


def postprocess(
    boxes: np.ndarray,
    confidences: np.ndarray,
    class_ids: np.ndarray,
    r: float,
    image_width: int,
    image_height: int,
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
    nms_threshold: float = NMS_THRESHOLD,
) -> list[Detection]:
    """Threshold, class-aware NMS, rescale to the canonical image, clip, drop empty boxes."""
    keep = confidences >= confidence_threshold
    boxes, confidences, class_ids = boxes[keep], confidences[keep], class_ids[keep]
    if len(boxes) == 0:
        return []
    xywh = np.concatenate((boxes[:, :2], boxes[:, 2:] - boxes[:, :2]), axis=1)
    # Score threshold 0 here: OpenCV's own check is strict (>), and the inclusive
    # threshold has already been applied above.
    # OpenCV's batched coordinate offsets can overlap across classes for negative boxes.
    indices = []
    for class_id in np.unique(class_ids):
        members = np.flatnonzero(class_ids == class_id)
        kept = cv2.dnn.NMSBoxes(xywh[members].tolist(), confidences[members].tolist(), 0.0, nms_threshold)
        indices.extend(members[np.asarray(kept, dtype=int).reshape(-1)])
    detections = []
    for i in indices:
        x1, y1, x2, y2 = boxes[i] / r
        x1, x2 = (round(float(x), 1) for x in np.clip([x1, x2], 0, image_width))
        y1, y2 = (round(float(y), 1) for y in np.clip([y1, y2], 0, image_height))
        if x2 <= x1 or y2 <= y1:
            continue
        class_id = int(class_ids[i])
        detections.append(
            Detection(
                class_id=class_id,
                label=COCO_CLASSES[class_id],
                score=round(float(confidences[i]), 4),
                box=(x1, y1, x2, y2),
            )
        )
    detections.sort(key=lambda d: (-d.score, d.class_id, d.box))
    return detections


# --- Model -------------------------------------------------------------------


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Detector:
    """A verified, loaded YOLOX-S session. Thread-safe for concurrent `detect` calls."""

    def __init__(self, model_path: Path, expected_sha256: str, confidence_threshold: float = CONFIDENCE_THRESHOLD) -> None:
        if not 0.0 < confidence_threshold <= 1.0:
            raise ValueError("Confidence threshold must be greater than 0 and at most 1")
        self.confidence_threshold = confidence_threshold
        try:
            actual = file_sha256(model_path)
        except FileNotFoundError as exc:
            raise ModelUnavailableError(f"Model file not found: {model_path.name}") from exc
        except OSError as exc:
            raise ModelUnavailableError(f"Model file could not be read: {model_path.name}") from exc
        if actual != expected_sha256:
            raise ModelUnavailableError(f"Model checksum mismatch: expected {expected_sha256}, got {actual}")
        self.sha256 = actual
        try:
            self.session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        except (OSError, EPFail, Fail, InvalidGraph, InvalidProtobuf, NoSuchFile, UnsupportedModel, RuntimeException) as exc:
            raise ModelUnavailableError(f"ONNX Runtime could not load the model: {exc}") from exc
        inputs, outputs = self.session.get_inputs(), self.session.get_outputs()
        if (
            len(inputs) != 1
            or inputs[0].shape != [1, 3, INPUT_SIZE, INPUT_SIZE]
            or len(outputs) != 1
            or outputs[0].shape != [1, 8400, 85]
        ):
            raise ModelUnavailableError("Model input/output signature is not the expected YOLOX-S export")
        self.input_name = inputs[0].name
        self.config = {
            "input_size": INPUT_SIZE,
            "confidence_threshold": self.confidence_threshold,
            "nms_threshold": NMS_THRESHOLD,
            "color_order": "BGR",
            "runtime": f"onnxruntime {ort.__version__}",
            "execution_provider": "CPUExecutionProvider",
        }
        # Canonical JSON: part of the baseline reuse key (spec 3.6.1).
        self.config_json = json.dumps(self.config, sort_keys=True, separators=(",", ":"))

    @property
    def description(self) -> str:
        return (
            f"{MODEL_NAME} · ONNX · {INPUT_SIZE}×{INPUT_SIZE} · conf {self.confidence_threshold}"
            f" · NMS {NMS_THRESHOLD} · sha256:{self.sha256[:12]}"
        )

    def detect(self, bgr: np.ndarray) -> DetectionResult:
        start = time.perf_counter()
        tensor, r = letterbox(bgr)
        output = self.session.run(None, {self.input_name: tensor})[0]
        if not isinstance(output, np.ndarray):
            raise RuntimeError("YOLOX-S inference did not return a dense tensor")
        boxes, confidences, class_ids = decode(output[0])
        detections = postprocess(boxes, confidences, class_ids, r, bgr.shape[1], bgr.shape[0],
                                 confidence_threshold=self.confidence_threshold)
        elapsed_ms = (time.perf_counter() - start) * 1000
        return DetectionResult(detections=detections, inference_ms=round(elapsed_ms, 1))


def load_detector(model_path: Path, expected_sha256: str, confidence_threshold: float = CONFIDENCE_THRESHOLD) -> Detector | None:
    """Load the model at startup. The API still starts without it; detection then returns 503."""
    try:
        detector = Detector(model_path, expected_sha256, confidence_threshold)
    except ModelUnavailableError as exc:
        logger.error("Detection model unavailable: %s. Run: python -m scripts.download_model", exc)
        return None
    logger.info("Detection model loaded: %s", detector.description)
    return detector
