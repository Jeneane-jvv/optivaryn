"""Controlled transformations (FR05): exact values, ranges, input preservation."""

import numpy as np
import pytest

from app.transforms import apply_transform, blur, brightness, contrast

PIXELS = np.array([[[0, 100, 255], [128, 50, 200]]], dtype=np.uint8)


def test_brightness_adds_offset_and_saturates():
    assert brightness(PIXELS, 30).tolist() == [[[30, 130, 255], [158, 80, 230]]]
    assert brightness(PIXELS, -60).tolist() == [[[0, 40, 195], [68, 0, 140]]]


def test_contrast_scales_around_mid_grey_and_saturates():
    assert contrast(PIXELS, 2.0).tolist() == [[[0, 72, 255], [128, 0, 255]]]
    assert contrast(PIXELS, 0.5).tolist() == [[[64, 114, 192], [128, 89, 164]]]


def test_neutral_values_leave_pixels_unchanged():
    assert np.array_equal(brightness(PIXELS, 0), PIXELS)
    assert np.array_equal(contrast(PIXELS, 1.0), PIXELS)


def test_blur_softens_edges_and_keeps_uniform_areas():
    edge = np.zeros((50, 50, 3), np.uint8)
    edge[:, 25:] = 255
    soft = blur(edge, 2.0)
    assert soft[25, 0, 0] == 0 and soft[25, 49, 0] == 255
    assert 0 < soft[25, 24, 0] < 255
    softer = blur(edge, 6.0)
    assert softer[25, 20, 0] > soft[25, 20, 0]  # larger sigma spreads further
    uniform = np.full((40, 40, 3), 90, np.uint8)
    assert np.array_equal(blur(uniform, 5.0), uniform)


@pytest.mark.parametrize("transform_type, value", [("brightness", -100), ("contrast", 3.0), ("blur", 10.0)])
def test_input_is_never_modified_and_shape_is_kept(transform_type, value):
    rng = np.random.default_rng(7)
    image = rng.integers(0, 256, (30, 40, 3), dtype=np.uint8)
    before = image.copy()
    result = apply_transform(image, transform_type, value)
    assert np.array_equal(image, before)
    assert result.shape == image.shape and result.dtype == np.uint8
    assert np.array_equal(result, apply_transform(image, transform_type, value))  # deterministic


@pytest.mark.parametrize(
    "transform_type, value",
    [
        ("brightness", 100.5),
        ("brightness", float("inf")),
        ("contrast", 0.19),
        ("contrast", float("nan")),
        ("blur", 0.4),
        ("blur", 10.01),
    ],
)
def test_out_of_range_or_non_finite_values_are_refused(transform_type, value):
    with pytest.raises(ValueError):
        apply_transform(PIXELS, transform_type, value)
