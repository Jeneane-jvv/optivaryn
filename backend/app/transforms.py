"""Controlled image transformations (FR05). Pure functions on BGR uint8 arrays.

The input array is never modified; each function returns a new array.
Brightness and contrast are per-value mappings applied with a lookup table,
which is exact, deterministic and needs no wider intermediate array.
"""

import cv2
import numpy as np

RANGES = {
    "brightness": (-100.0, 100.0),  # offset added to every channel value
    "contrast": (0.2, 3.0),  # factor around mid-grey 128
    "blur": (0.5, 10.0),  # Gaussian sigma in pixels
}


def _apply_lut(bgr: np.ndarray, mapping: np.ndarray) -> np.ndarray:
    table = np.clip(np.rint(mapping), 0, 255).astype(np.uint8)
    return cv2.LUT(bgr, table)


def brightness(bgr: np.ndarray, offset: float) -> np.ndarray:
    return _apply_lut(bgr, np.arange(256, dtype=np.float64) + offset)


def contrast(bgr: np.ndarray, factor: float) -> np.ndarray:
    return _apply_lut(bgr, (np.arange(256, dtype=np.float64) - 128.0) * factor + 128.0)


def blur(bgr: np.ndarray, sigma: float) -> np.ndarray:
    # Kernel size (0, 0): OpenCV derives it from sigma (about 6 sigma wide).
    return cv2.GaussianBlur(bgr, (0, 0), sigmaX=sigma, sigmaY=sigma, borderType=cv2.BORDER_REFLECT_101)


_FUNCTIONS = {"brightness": brightness, "contrast": contrast, "blur": blur}


def apply_transform(bgr: np.ndarray, transform_type: str, value: float) -> np.ndarray:
    low, high = RANGES[transform_type]
    if not (np.isfinite(value) and low <= value <= high):
        raise ValueError(f"{transform_type} value {value} is outside {low}..{high}")
    return _FUNCTIONS[transform_type](bgr, value)
