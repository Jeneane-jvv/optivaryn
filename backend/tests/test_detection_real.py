"""Real YOLOX-S inference end to end (AC02, AC08, NFR01).

These tests run the actual pinned model. The input is a stop sign drawn in
code at a known position, so the box position can be checked exactly.
"""

import hashlib

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import detection, main
from app.config import MODEL_SHA256
from app.detection import Detector
from conftest import STOP_SIGN_BOX, box_iou, stop_sign_bgr, stop_sign_jpeg, upload


def stop_signs(run: dict) -> list[dict]:
    return [d for d in run["detections"] if d["label"] == "stop sign"]


def test_model_loads_verified_and_health_reports_it(model_client):
    model = model_client.get("/api/health").json()["model"]
    assert model == {"name": "YOLOX-S", "sha256": MODEL_SHA256, "loaded": True}


def test_stop_sign_is_detected_at_its_drawn_position(model_client):
    media = upload(model_client, stop_sign_jpeg(), "stop.jpg").json()
    response = model_client.post(f"/api/media/{media['id']}/detections")
    assert response.status_code == 200
    run = response.json()
    found = stop_signs(run)
    assert len(found) == 1
    assert found[0]["score"] >= 0.5
    assert box_iou(found[0]["box"], STOP_SIGN_BOX) >= 0.85
    assert run["count"] == len(run["detections"])
    assert run["model"] == {"name": "YOLOX-S", "sha256": MODEL_SHA256}
    assert run["config"]["input_size"] == 640 and run["config"]["confidence_threshold"] == 0.25
    assert 0 < run["inference_ms"] <= 2000  # NFR01


def test_exif_rotated_photo_is_detected_in_display_orientation(model_client):
    media = upload(model_client, stop_sign_jpeg(exif_orientation=6), "rotated.jpg").json()
    assert (media["width"], media["height"]) == (960, 640)  # stored pixels are 640x960
    run = model_client.post(f"/api/media/{media['id']}/detections").json()
    found = stop_signs(run)
    assert len(found) == 1
    assert box_iou(found[0]["box"], STOP_SIGN_BOX) >= 0.85


def test_repeat_request_returns_the_stored_run(model_client):
    media = upload(model_client, stop_sign_jpeg(), "stop.jpg").json()
    first = model_client.post(f"/api/media/{media['id']}/detections").json()
    second = model_client.post(f"/api/media/{media['id']}/detections").json()
    assert second == first


def test_inference_is_deterministic(model_settings):
    detector = Detector(model_settings.model_path, MODEL_SHA256)
    image = stop_sign_bgr()
    assert detector.detect(image).detections == detector.detect(image.copy()).detections


def test_blank_image_gives_no_detections(model_settings):
    detector = Detector(model_settings.model_path, MODEL_SHA256)
    assert detector.detect(np.full((480, 640, 3), 127, np.uint8)).detections == []


def test_unknown_media_returns_404(model_client):
    assert model_client.post("/api/media/0123456789abcdef0123456789abcdef/detections").status_code == 404


def test_without_the_model_detection_returns_503(client):
    assert client.get("/api/health").json()["model"]["loaded"] is False
    media = upload(client, stop_sign_jpeg(), "stop.jpg").json()
    response = client.post(f"/api/media/{media['id']}/detections")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "MODEL_UNAVAILABLE"


@pytest.mark.parametrize("failure", ["unreadable", "wrong_checksum", "corrupt_onnx"])
def test_expected_model_failure_leaves_other_endpoints_available(settings, monkeypatch, failure):
    settings.models_dir.mkdir()
    corrupted = b"not a valid ONNX graph"
    settings.model_path.write_bytes(corrupted)
    if failure == "unreadable":
        def deny_read(_path):
            raise PermissionError("simulated read failure")

        monkeypatch.setattr(detection, "file_sha256", deny_read)
    elif failure == "corrupt_onnx":
        monkeypatch.setattr(main, "MODEL_SHA256", hashlib.sha256(corrupted).hexdigest())

    with TestClient(main.create_app(settings), base_url="http://localhost") as client:
        assert client.get("/api/health").json()["model"]["loaded"] is False
        assert client.get("/api/experiments").json() == {"items": [], "total": 0}
        reference = client.post("/api/integrity/references", json={"label": "Fixture", "sha256": "a" * 64})
        assert reference.status_code == 201
        assert client.get("/api/integrity/references").json()[0]["id"] == reference.json()["id"]
        media = upload(client, stop_sign_jpeg(), "stop.jpg").json()
        response = client.post(f"/api/media/{media['id']}/detections")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "MODEL_UNAVAILABLE"


def test_unexpected_model_loader_error_is_not_hidden(settings, monkeypatch):
    monkeypatch.setattr(detection, "file_sha256", lambda _: MODEL_SHA256)

    def broken_session(*args, **kwargs):
        raise TypeError("programming error")

    monkeypatch.setattr(detection.ort, "InferenceSession", broken_session)
    with pytest.raises(TypeError, match="programming error"):
        with TestClient(main.create_app(settings), base_url="http://localhost"):
            pytest.fail("unexpected startup error was hidden")
