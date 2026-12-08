"""Detection runs and experiments: orchestration and persistence (FR04-FR06, FR10, FR11).

Heavy work (decoding, transformation, inference) happens before the write
transaction. Inside it, everything the new rows depend on is checked again,
so a deletion that ran in the meantime produces a clear 404/409 instead of
an inconsistent record.
"""

import json
import sqlite3
import uuid
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .comparison import compare
from .config import Settings
from .db import read_snapshot, transaction, utc_now
from .detection import MODEL_NAME, Detector, DetectionResult
from .errors import ApiError
from .media import commit_with_files, get_media, insert_media, load_canonical, make_preview, media_row
from .transforms import apply_transform


def to_bgr(image: Image.Image) -> np.ndarray:
    return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)


# --- Detection runs ----------------------------------------------------------


def find_reusable_run(conn: sqlite3.Connection, media_id: str, detector: Detector) -> sqlite3.Row | None:
    """A run on the same media with the same model checksum and configuration (spec 3.6.1)."""
    return conn.execute(
        "SELECT * FROM detection_runs WHERE media_id = ? AND model_sha256 = ? AND config_json = ?"
        " ORDER BY created_at, rowid LIMIT 1",
        (media_id, detector.sha256, detector.config_json),
    ).fetchone()


def _run_row(media_id: str, detector: Detector, result: DetectionResult) -> dict:
    return {
        "id": uuid.uuid4().hex,
        "media_id": media_id,
        "model_name": MODEL_NAME,
        "model_sha256": detector.sha256,
        "config_json": detector.config_json,
        "detections_json": json.dumps([d.to_dict() for d in result.detections]),
        "detection_count": len(result.detections),
        "inference_ms": result.inference_ms,
        "created_at": utc_now(),
    }


def _insert_run(conn: sqlite3.Connection, row: dict) -> None:
    conn.execute(
        "INSERT INTO detection_runs (id, media_id, model_name, model_sha256, config_json, detections_json,"
        " detection_count, inference_ms, created_at)"
        " VALUES (:id, :media_id, :model_name, :model_sha256, :config_json, :detections_json,"
        " :detection_count, :inference_ms, :created_at)",
        row,
    )


def run_to_api(row: sqlite3.Row | dict) -> dict:
    return {
        "id": row["id"],
        "media_id": row["media_id"],
        "model": {"name": row["model_name"], "sha256": row["model_sha256"]},
        "config": json.loads(row["config_json"]),
        "detections": json.loads(row["detections_json"]),
        "count": row["detection_count"],
        "inference_ms": row["inference_ms"],
        "created_at": row["created_at"],
    }


def _media_exists(conn: sqlite3.Connection, media_id: str) -> bool:
    return conn.execute("SELECT 1 FROM media WHERE id = ?", (media_id,)).fetchone() is not None


def detect_media(conn: sqlite3.Connection, settings: Settings, detector: Detector, media_id: str) -> dict:
    """Run detection on stored media, or return the existing run for the same model and settings."""
    media = get_media(conn, media_id)
    existing = find_reusable_run(conn, media_id, detector)
    if existing is not None:
        return run_to_api(existing)
    result = detector.detect(to_bgr(load_canonical(settings, media)))
    row = _run_row(media_id, detector, result)
    with transaction(conn):
        if not _media_exists(conn, media_id):
            raise ApiError(404, "NOT_FOUND", "Media not found.")
        _insert_run(conn, row)
    return run_to_api(row)


# --- Experiments -------------------------------------------------------------


def create_experiment(
    conn: sqlite3.Connection,
    settings: Settings,
    detector: Detector,
    media_id: str,
    transform_type: str,
    value: float,
) -> dict:
    """Transform a copy of an original, detect on both, compare and store a draft (spec 3.6.2)."""
    original = get_media(conn, media_id)
    if original["kind"] != "original":
        raise ApiError(422, "VALIDATION_ERROR", "Experiments start from an uploaded original image.")
    bgr = to_bgr(load_canonical(settings, original))

    reused = find_reusable_run(conn, media_id, detector)
    new_baseline: dict | None = None
    if reused is None:
        new_baseline = _run_row(media_id, detector, detector.detect(bgr))
        baseline = run_to_api(new_baseline)
    else:
        baseline = run_to_api(reused)

    transformed = apply_transform(bgr, transform_type, value)
    del bgr
    ok, encoded = cv2.imencode(".png", transformed)  # lossless; OpenCV writes no metadata
    if not ok:
        raise RuntimeError("PNG encoding failed")
    png = encoded.tobytes()
    preview = make_preview(Image.fromarray(cv2.cvtColor(transformed, cv2.COLOR_BGR2RGB)), settings)
    height, width = transformed.shape[:2]
    derived = media_row(
        "derived", media_id, f"{Path(original['display_name']).stem}-{transform_type}.png", "png", width, height, png
    )
    experiment_run = _run_row(derived["id"], detector, detector.detect(transformed))
    del transformed

    comparison = compare(baseline["detections"], json.loads(experiment_run["detections_json"]))
    now = utc_now()
    experiment = {
        "id": uuid.uuid4().hex,
        "status": "draft",
        "original_media_id": media_id,
        "derived_media_id": derived["id"],
        "transform_type": transform_type,
        "transform_params": json.dumps({"value": value}),
        "baseline_run_id": baseline["id"],
        "experiment_run_id": experiment_run["id"],
        "comparison_json": json.dumps(comparison),
        "notes": None,
        "created_at": now,
        "saved_at": None,
    }

    def write_rows(c: sqlite3.Connection) -> None:
        # Re-checked under the write lock: a deletion may have run during the heavy work.
        if not _media_exists(c, media_id):
            raise ApiError(404, "NOT_FOUND", "The original image was deleted while the experiment was running.")
        if new_baseline is not None:
            _insert_run(c, new_baseline)
        elif c.execute("SELECT 1 FROM detection_runs WHERE id = ?", (baseline["id"],)).fetchone() is None:
            raise ApiError(
                409, "CONFLICT", "The baseline detection was deleted while the experiment was running. Run it again."
            )
        insert_media(c, derived)
        _insert_run(c, experiment_run)
        c.execute(
            "INSERT INTO experiments (id, status, original_media_id, derived_media_id, transform_type,"
            " transform_params, baseline_run_id, experiment_run_id, comparison_json, notes, created_at, saved_at)"
            " VALUES (:id, :status, :original_media_id, :derived_media_id, :transform_type, :transform_params,"
            " :baseline_run_id, :experiment_run_id, :comparison_json, :notes, :created_at, :saved_at)",
            experiment,
        )

    commit_with_files(conn, settings, [(derived["stored_name"], png), (derived["preview_name"], preview)], write_rows)
    return get_experiment(conn, experiment["id"])


def _get_experiment_row(conn: sqlite3.Connection, experiment_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM experiments WHERE id = ?", (experiment_id,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Experiment not found.")
    return row


def _get_run(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row:
    return conn.execute("SELECT * FROM detection_runs WHERE id = ?", (run_id,)).fetchone()


def get_experiment(conn: sqlite3.Connection, experiment_id: str) -> dict:
    """One experiment with its media and runs, read from a single snapshot.

    A concurrent deletion either happened before the snapshot (404) or is not
    visible at all; it can never leave the record half-assembled.
    """
    with read_snapshot(conn):
        exp = _get_experiment_row(conn, experiment_id)
        original = get_media(conn, exp["original_media_id"])
        derived = get_media(conn, exp["derived_media_id"])
        baseline = _get_run(conn, exp["baseline_run_id"])
        experiment_run = _get_run(conn, exp["experiment_run_id"])
    return {
        "id": exp["id"],
        "status": exp["status"],
        "transform": {"type": exp["transform_type"], **json.loads(exp["transform_params"])},
        "original": dict(original),
        "derived": dict(derived),
        "baseline": run_to_api(baseline),
        "experiment": run_to_api(experiment_run),
        "comparison": json.loads(exp["comparison_json"]),
        "notes": exp["notes"],
        "created_at": exp["created_at"],
        "saved_at": exp["saved_at"],
    }


def save_experiment(conn: sqlite3.Connection, experiment_id: str, notes: str | None) -> dict:
    """Mark a draft as saved (FR10). Saving again is allowed and only updates notes if given."""
    with transaction(conn):
        exp = _get_experiment_row(conn, experiment_id)
        if exp["status"] == "draft":
            conn.execute(
                "UPDATE experiments SET status = 'saved', saved_at = ?, notes = ? WHERE id = ?",
                (utc_now(), notes or None, experiment_id),
            )
        elif notes is not None:
            conn.execute("UPDATE experiments SET notes = ? WHERE id = ?", (notes or None, experiment_id))
    return get_experiment(conn, experiment_id)


def list_saved_experiments(conn: sqlite3.Connection, limit: int, offset: int) -> dict:
    """A page of saved experiments; the total and the page come from the same snapshot."""
    with read_snapshot(conn):
        total = conn.execute("SELECT COUNT(*) FROM experiments WHERE status = 'saved'").fetchone()[0]
        rows = conn.execute(
            "SELECT e.*, m.display_name AS original_display_name,"
            " b.detection_count AS baseline_count, r.detection_count AS experiment_count"
            " FROM experiments e"
            " JOIN media m ON m.id = e.original_media_id"
            " JOIN detection_runs b ON b.id = e.baseline_run_id"
            " JOIN detection_runs r ON r.id = e.experiment_run_id"
            " WHERE e.status = 'saved' ORDER BY e.saved_at DESC, e.rowid DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    items = [
        {
            "id": row["id"],
            "transform": {"type": row["transform_type"], **json.loads(row["transform_params"])},
            "original_media_id": row["original_media_id"],
            "derived_media_id": row["derived_media_id"],
            "original_display_name": row["original_display_name"],
            "baseline_count": row["baseline_count"],
            "experiment_count": row["experiment_count"],
            "matched_count": len(json.loads(row["comparison_json"])["matched"]),
            "notes": row["notes"],
            "created_at": row["created_at"],
            "saved_at": row["saved_at"],
        }
        for row in rows
    ]
    return {"items": items, "total": total}
