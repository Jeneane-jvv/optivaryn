"""Detection pre- and post-processing, checked without the model (spec 3.1.2)."""

import numpy as np
import pytest

from app.config import MODEL_SHA256
from app.detection import COCO_CLASSES, Detector, ModelUnavailableError, decode, letterbox, load_detector, postprocess


def test_coco_class_list():
    assert len(COCO_CLASSES) == 80
    assert (COCO_CLASSES[0], COCO_CLASSES[11], COCO_CLASSES[79]) == ("person", "stop sign", "toothbrush")


# --- Letterbox ---------------------------------------------------------------


def test_letterbox_scales_to_fit_places_top_left_and_pads_with_114():
    image = np.full((480, 960, 3), 7, np.uint8)
    tensor, r = letterbox(image)
    assert r == pytest.approx(640 / 960)
    assert tensor.shape == (1, 3, 640, 640) and tensor.dtype == np.float32
    assert (tensor[0, :, :320, :] == 7).all()  # 960x480 scaled to 640x320
    assert (tensor[0, :, 320:, :] == 114).all()


def test_letterbox_uses_scale_of_the_limiting_side_for_portrait_images():
    tensor, r = letterbox(np.zeros((1000, 500, 3), np.uint8))
    assert r == pytest.approx(0.64)
    assert (tensor[0, :, :, :320] == 0).all() and (tensor[0, :, :, 320:] == 114).all()


def test_letterbox_keeps_bgr_channel_order_and_0_255_range():
    image = np.zeros((64, 64, 3), np.uint8)
    image[..., 0], image[..., 1], image[..., 2] = 10, 20, 250
    tensor, _ = letterbox(image)
    assert [tensor[0, c, 0, 0] for c in range(3)] == [10, 20, 250]


# --- Decoding ----------------------------------------------------------------


def test_decode_matches_hand_computed_cells():
    raw = np.zeros((8400, 85), np.float32)
    # Stride-16 anchors start after the 80x80 stride-8 anchors; cell (x=3, y=2) is 6400 + 2*40 + 3.
    i = 6400 + 2 * 40 + 3
    raw[i, :5] = [0.5, 0.25, np.log(2.0), 0.0, 0.8]
    raw[i, 5 + 11] = 0.9  # stop sign
    raw[i, 5 + 0] = 0.1
    boxes, confidences, class_ids = decode(raw)
    # centre (56, 36) = ((3 + 0.5) * 16, (2 + 0.25) * 16); size (32, 16) = (e^ln2 * 16, e^0 * 16)
    assert boxes[i] == pytest.approx([40, 28, 72, 44])
    assert confidences[i] == pytest.approx(0.8 * 0.9)
    assert class_ids[i] == 11
    # Last anchor: stride 32, cell (19, 19), zero offsets -> centre (608, 608), size 32.
    assert boxes[8399] == pytest.approx([592, 592, 624, 624])
    # First anchor: stride 8, cell (0, 0) -> centre (0, 0), size 8.
    assert boxes[0] == pytest.approx([-4, -4, 4, 4])


# --- Threshold, NMS, rescale and clip ----------------------------------------


def run_postprocess(boxes, confidences, class_ids, r=1.0, width=1000, height=800):
    return postprocess(
        np.array(boxes, np.float32), np.array(confidences, np.float32), np.array(class_ids), r, width, height
    )


def test_boxes_are_rescaled_clipped_and_empty_boxes_dropped():
    detections = run_postprocess(
        [[100, 100, 200, 200], [-10, 380, 60, 420], [600, 600, 700, 700]], [0.9, 0.8, 0.7], [0, 1, 2], r=0.5
    )
    # /0.5 -> [200,200,400,400]; [-20,760,120,840] clipped to the 1000x800 image; the third lies outside.
    assert [d.box for d in detections] == [(200.0, 200.0, 400.0, 400.0), (0.0, 760.0, 120.0, 800.0)]
    assert [d.label for d in detections] == ["person", "bicycle"]


def test_boxes_that_round_to_zero_area_at_image_edges_are_dropped():
    detections = run_postprocess(
        [[-1, 2, 0.04, 8], [2, 9.96, 8, 11], [9.94, -1, 11, 1]],
        [0.9, 0.8, 0.7], [0, 1, 2], width=10, height=10,
    )
    assert [d.box for d in detections] == [(9.9, 0.0, 10.0, 1.0)]


def test_confidence_threshold_is_inclusive_at_0_25():
    detections = run_postprocess([[0, 0, 10, 10], [50, 50, 60, 60]], [0.2499, 0.25], [0, 0])
    assert [d.score for d in detections] == [0.25]


def test_nms_is_class_aware():
    detections = run_postprocess(
        [[0, 0, 100, 100], [5, 5, 105, 105], [0, 0, 100, 100], [300, 300, 400, 400]],
        [0.9, 0.8, 0.7, 0.6],
        [0, 0, 1, 0],
    )
    # The 0.8 person overlaps the 0.9 person (IoU 0.82) and is suppressed; the bicycle is another class.
    assert [(d.label, d.score) for d in detections] == [("person", 0.9), ("bicycle", 0.7), ("person", 0.6)]


def test_negative_coordinates_do_not_suppress_other_classes():
    detections = run_postprocess(
        [[0, 0, 20, 20], [-21, -21, 7, 7], [-21, -21, 7, 7]],
        [0.9, 0.8, 0.7], [0, 1, 1],
    )
    assert [(d.class_id, d.box) for d in detections] == [
        (0, (0.0, 0.0, 20.0, 20.0)), (1, (0.0, 0.0, 7.0, 7.0)),
    ]


def test_no_candidates_gives_no_detections():
    assert run_postprocess(np.zeros((0, 4)), [], []) == []
    assert run_postprocess([[0, 0, 10, 10]], [0.1], [0]) == []


# --- Model loading -----------------------------------------------------------


def test_missing_model_is_reported_as_unavailable(tmp_path):
    with pytest.raises(ModelUnavailableError, match="not found"):
        Detector(tmp_path / "missing.onnx", MODEL_SHA256)
    assert load_detector(tmp_path / "missing.onnx", MODEL_SHA256) is None


def test_model_with_wrong_checksum_is_refused(tmp_path):
    fake = tmp_path / "model.onnx"
    fake.write_bytes(b"not the pinned model")
    with pytest.raises(ModelUnavailableError, match="checksum mismatch"):
        Detector(fake, MODEL_SHA256)


def test_configurable_confidence_cutoff():
    boxes = np.array([[0, 0, 10, 10], [20, 20, 30, 30], [40, 40, 50, 50]], np.float32)
    scores = np.array([0.31, 0.62, 0.95], np.float32)
    classes = np.array([59, 58, 63])
    assert [d.score for d in postprocess(boxes, scores, classes, 1, 100, 100, confidence_threshold=0.6)] == [0.95, 0.62]


def test_threshold_environment(monkeypatch):
    from app.config import load_settings

    monkeypatch.setenv("OPTIVARYN_CONFIDENCE_THRESHOLD", "0.60")
    assert load_settings().confidence_threshold == 0.6


@pytest.mark.parametrize("value", ["0", "-0.1", "1.1", "nan", "inf", "bad"])
def test_invalid_threshold_environment(monkeypatch, value):
    from app.config import load_settings

    monkeypatch.setenv("OPTIVARYN_CONFIDENCE_THRESHOLD", value)
    with pytest.raises(ValueError):
        load_settings()
