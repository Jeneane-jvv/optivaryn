"""Experiments end to end with the real model (FR05, FR06, FR10, FR11, AC03, AC06).

Also covers deletions that happen while an experiment is being computed or
read.
"""

import hashlib

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import experiments as experiments_module
from app.db import connect, transaction
from app.experiments import to_bgr
from app.main import create_app
from app.media import delete_experiment, get_media, load_canonical
from app.transforms import apply_transform
from app.web import get_conn
from conftest import media_files, stop_sign_jpeg, upload


def create(client, media_id: str, transform_type: str = "brightness", value: float = -40):
    return client.post("/api/experiments", json={"media_id": media_id, "transform": {"type": transform_type, "value": value}})


@pytest.fixture
def original(model_client):
    return upload(model_client, stop_sign_jpeg(), "stop.jpg").json()


def count(settings, table: str) -> int:
    conn = connect(settings.db_path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


# --- Creation ----------------------------------------------------------------


def test_experiment_transforms_a_copy_and_preserves_the_original(model_client, model_settings, original):
    stored_original = model_settings.media_dir / f"{original['id']}.jpg"
    original_bytes = stored_original.read_bytes()

    response = create(model_client, original["id"], "brightness", -40)
    assert response.status_code == 201
    exp = response.json()
    assert exp["status"] == "draft" and exp["saved_at"] is None
    assert exp["transform"] == {"type": "brightness", "value": -40}
    assert exp["original"] == original

    # AC03: original bytes and hash unchanged.
    assert stored_original.read_bytes() == original_bytes
    assert hashlib.sha256(stored_original.read_bytes()).hexdigest() == original["sha256"]

    # Derived image: lossless PNG of exactly the transformed canonical image, no metadata.
    derived = exp["derived"]
    assert derived["kind"] == "derived" and derived["format"] == "png"
    assert (derived["width"], derived["height"]) == (original["width"], original["height"])
    derived_path = model_settings.media_dir / f"{derived['id']}.png"
    assert hashlib.sha256(derived_path.read_bytes()).hexdigest() == derived["sha256"]
    conn = connect(model_settings.db_path)
    try:
        expected = apply_transform(to_bgr(load_canonical(model_settings, get_media(conn, original["id"]))), "brightness", -40)
    finally:
        conn.close()
    assert np.array_equal(cv2.imread(str(derived_path), cv2.IMREAD_UNCHANGED), expected)
    with Image.open(derived_path) as png:
        assert len(png.getexif()) == 0 and "exif" not in png.info
    assert model_client.get(f"/api/media/{derived['id']}/preview").status_code == 200

    # Both detection runs are stored with the comparison.
    assert exp["baseline"]["media_id"] == original["id"]
    assert exp["experiment"]["media_id"] == derived["id"]
    counts = exp["comparison"]["class_counts"]
    assert sum(c["baseline"] for c in counts.values()) == exp["baseline"]["count"]
    assert sum(c["experiment"] for c in counts.values()) == exp["experiment"]["count"]


def test_mild_brightness_change_keeps_the_stop_sign_matched(model_client, original):
    exp = create(model_client, original["id"], "brightness", -40).json()
    matched = exp["comparison"]["matched"]
    assert [m["label"] for m in matched] == ["stop sign"]
    assert matched[0]["iou"] >= 0.8
    assert matched[0]["score_change"] == pytest.approx(
        matched[0]["experiment_score"] - matched[0]["baseline_score"], abs=1e-4
    )


@pytest.mark.parametrize("transform_type, value", [("brightness", 100), ("contrast", 0.2), ("contrast", 3.0), ("blur", 10)])
def test_each_transformation_at_its_range_limits(model_client, original, transform_type, value):
    response = create(model_client, original["id"], transform_type, value)
    assert response.status_code == 201
    assert response.json()["transform"] == {"type": transform_type, "value": value}


def test_baseline_detection_is_reused(model_client, original):
    run = model_client.post(f"/api/media/{original['id']}/detections").json()
    first = create(model_client, original["id"], "blur", 2).json()
    second = create(model_client, original["id"], "contrast", 1.5).json()
    assert first["baseline"]["id"] == second["baseline"]["id"] == run["id"]
    assert first["experiment"]["id"] != second["experiment"]["id"]


@pytest.mark.parametrize(
    "transform",
    [
        {"type": "brightness", "value": 101},
        {"type": "contrast", "value": 0.19},
        {"type": "blur", "value": 0.4},
        {"type": "blur", "value": 10.5},
        {"type": "rotate", "value": 1},
        {"type": "blur", "value": "strong"},
        {"type": "blur"},
        {"type": "blur", "value": 2, "extra": 1},
    ],
)
def test_invalid_transformations_are_rejected(model_client, original, transform):
    response = model_client.post("/api/experiments", json={"media_id": original["id"], "transform": transform})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_values_are_rejected(model_client, original, literal):
    body = f'{{"media_id": "{original["id"]}", "transform": {{"type": "brightness", "value": {literal}}}}}'
    response = model_client.post("/api/experiments", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_experiment_requires_an_existing_original(model_client, original):
    derived_id = create(model_client, original["id"]).json()["derived"]["id"]
    assert create(model_client, derived_id).status_code == 422
    missing = create(model_client, "0123456789abcdef0123456789abcdef")
    assert missing.status_code == 404


# --- Save, history, retrieval ------------------------------------------------


def test_save_is_idempotent_and_history_lists_saved_only(model_client, original):
    first = create(model_client, original["id"], "blur", 2).json()
    second = create(model_client, original["id"], "contrast", 2).json()
    assert model_client.get("/api/experiments").json() == {"items": [], "total": 0}  # drafts are not listed

    saved = model_client.patch(f"/api/experiments/{first['id']}", json={"status": "saved", "notes": " First run "})
    assert saved.status_code == 200
    saved = saved.json()
    assert saved["status"] == "saved" and saved["saved_at"] and saved["notes"] == "First run"
    again = model_client.patch(f"/api/experiments/{first['id']}", json={"status": "saved"}).json()
    assert (again["saved_at"], again["notes"]) == (saved["saved_at"], "First run")
    edited = model_client.patch(f"/api/experiments/{first['id']}", json={"status": "saved", "notes": "Edited"}).json()
    assert edited["notes"] == "Edited" and edited["saved_at"] == saved["saved_at"]

    model_client.patch(f"/api/experiments/{second['id']}", json={"status": "saved"})
    page = model_client.get("/api/experiments").json()
    assert page["total"] == 2
    assert [item["id"] for item in page["items"]] == [second["id"], first["id"]]  # newest first
    summary = page["items"][1]
    assert summary["original_display_name"] == "stop.jpg"
    assert summary["transform"] == {"type": "blur", "value": 2}
    assert summary["baseline_count"] == first["baseline"]["count"]
    assert summary["matched_count"] == len(first["comparison"]["matched"])
    paged = model_client.get("/api/experiments", params={"limit": 1, "offset": 1}).json()
    assert [item["id"] for item in paged["items"]] == [first["id"]] and paged["total"] == 2


@pytest.mark.parametrize("params", [
    {"limit": 0}, {"limit": 101}, {"offset": -1}, {"limit": "x"}, {"offset": 2**63},
])
def test_invalid_paging_is_rejected(client, params):
    response = client.get("/api/experiments", params=params)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_maximum_sqlite_offset_is_accepted(client):
    response = client.get("/api/experiments", params={"offset": 2**63 - 1})
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0}


@pytest.mark.parametrize("body", [{"status": "draft"}, {"status": "saved", "notes": "x" * 2001}, {"notes": "x"}])
def test_invalid_updates_are_rejected(model_client, original, body):
    exp = create(model_client, original["id"]).json()
    assert model_client.patch(f"/api/experiments/{exp['id']}", json=body).status_code == 422


def test_unknown_experiment_returns_404(model_client):
    unknown = "0123456789abcdef0123456789abcdef"
    assert model_client.get(f"/api/experiments/{unknown}").status_code == 404
    assert model_client.patch(f"/api/experiments/{unknown}", json={"status": "saved"}).status_code == 404
    assert model_client.delete(f"/api/experiments/{unknown}").status_code == 404


def test_saved_experiment_is_intact_after_a_restart(model_settings):
    with TestClient(create_app(model_settings), base_url="http://localhost") as first_run:
        media = upload(first_run, stop_sign_jpeg(), "stop.jpg").json()
        exp = create(first_run, media["id"], "blur", 3).json()
        saved = first_run.patch(f"/api/experiments/{exp['id']}", json={"status": "saved", "notes": "kept"}).json()
    with TestClient(create_app(model_settings), base_url="http://localhost") as second_run:
        assert second_run.get(f"/api/experiments/{exp['id']}").json() == saved
        assert [item["id"] for item in second_run.get("/api/experiments").json()["items"]] == [exp["id"]]
        assert second_run.get(f"/api/media/{saved['derived']['id']}/preview").status_code == 200


# --- Deletion and concurrency ------------------------------------------


def test_deleting_one_experiment_keeps_shared_original_and_baseline(model_client, model_settings, original):
    first = create(model_client, original["id"], "blur", 2).json()
    second = create(model_client, original["id"], "contrast", 2).json()
    assert model_client.delete(f"/api/experiments/{first['id']}").status_code == 204
    assert model_client.get(f"/api/experiments/{first['id']}").status_code == 404
    assert model_client.get(f"/api/experiments/{second['id']}").json() == second
    assert model_client.get(f"/api/media/{original['id']}/preview").status_code == 200

    assert model_client.delete(f"/api/experiments/{second['id']}").status_code == 204
    assert model_client.get(f"/api/media/{original['id']}").status_code == 404
    assert media_files(model_settings) == []
    assert count(model_settings, "detection_runs") == 0


def test_original_deleted_during_computation_gives_404_and_stores_nothing(model_client, model_settings, original, monkeypatch):
    earlier = create(model_client, original["id"]).json()
    real_compare = experiments_module.compare

    def delete_last_experiment_then_compare(*args):
        conn = connect(model_settings.db_path)
        try:
            delete_experiment(conn, model_settings, earlier["id"])  # also removes the original and its baseline
        finally:
            conn.close()
        return real_compare(*args)

    monkeypatch.setattr(experiments_module, "compare", delete_last_experiment_then_compare)
    response = create(model_client, original["id"], "blur", 2)
    assert response.status_code == 404
    assert media_files(model_settings) == []
    assert [count(model_settings, t) for t in ("experiments", "media", "detection_runs")] == [0, 0, 0]


def delete_when_statement_runs(client, settings, experiment_id: str, sql_prefix: str) -> list[bool]:
    """Route reads use a connection that deletes the experiment, from a second connection,
    just before the first statement starting with `sql_prefix` runs. Returns the deletion results."""
    deleted: list[bool] = []

    def get_conn_with_concurrent_deletion():
        conn = connect(settings.db_path)

        def on_statement(sql: str) -> None:
            if sql.startswith(sql_prefix) and not deleted:
                other = connect(settings.db_path)
                try:
                    deleted.append(delete_experiment(other, settings, experiment_id))
                finally:
                    other.close()

        conn.set_trace_callback(on_statement)
        try:
            yield conn
        finally:
            conn.close()

    client.app.dependency_overrides[get_conn] = get_conn_with_concurrent_deletion
    return deleted


def test_experiment_read_is_complete_when_deleted_between_reads(model_client, model_settings, original):
    exp = create(model_client, original["id"], "blur", 2).json()
    deleted = delete_when_statement_runs(model_client, model_settings, exp["id"], "SELECT * FROM detection_runs")

    response = model_client.get(f"/api/experiments/{exp['id']}")
    assert deleted == [True]  # the deletion committed between the experiment row and its runs
    assert response.status_code == 200
    assert response.json() == exp  # one consistent snapshot, not a half-deleted record

    model_client.app.dependency_overrides.clear()
    assert model_client.get(f"/api/experiments/{exp['id']}").status_code == 404


def test_history_total_matches_items_when_deleted_between_reads(model_client, model_settings, original):
    first = create(model_client, original["id"], "blur", 2).json()
    second = create(model_client, original["id"], "contrast", 2).json()
    for exp in (first, second):
        model_client.patch(f"/api/experiments/{exp['id']}", json={"status": "saved"})
    deleted = delete_when_statement_runs(model_client, model_settings, first["id"], "SELECT e.*")

    page = model_client.get("/api/experiments").json()
    assert deleted == [True]  # the deletion committed between the count and the page query
    assert page["total"] == len(page["items"]) == 2

    model_client.app.dependency_overrides.clear()
    page = model_client.get("/api/experiments").json()
    assert page["total"] == len(page["items"]) == 1


def test_baseline_deleted_during_computation_gives_409_and_stores_nothing(model_client, model_settings, original, monkeypatch):
    earlier = create(model_client, original["id"]).json()
    real_compare = experiments_module.compare
    files_before: list[str] = []

    def remove_baseline_then_compare(*args):
        conn = connect(model_settings.db_path)
        try:
            with transaction(conn):  # the earlier experiment and its baseline go; the original stays
                conn.execute("DELETE FROM experiments WHERE id = ?", (earlier["id"],))
                conn.execute("DELETE FROM detection_runs WHERE media_id = ?", (earlier["derived"]["id"],))
                conn.execute("DELETE FROM media WHERE id = ?", (earlier["derived"]["id"],))
                conn.execute("DELETE FROM detection_runs WHERE id = ?", (earlier["baseline"]["id"],))
        finally:
            conn.close()
        files_before.extend(media_files(model_settings))
        return real_compare(*args)

    monkeypatch.setattr(experiments_module, "compare", remove_baseline_then_compare)
    response = create(model_client, original["id"], "blur", 2)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"
    assert media_files(model_settings) == files_before  # no derived files left behind
    assert [count(model_settings, t) for t in ("experiments", "media", "detection_runs")] == [0, 1, 0]
