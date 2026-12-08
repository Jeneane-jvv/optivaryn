"""Transactional storage, shared-reference-safe deletion and startup retention.

Design references: spec 3.6.2–3.6.4, AC10.

These tests insert experiment rows directly to control retention timestamps.
Originals are uploaded through the API.
"""

import hashlib
import json
import os
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import media as media_module
from app.comparison import compare
from app.db import connect, transaction, utc_now
from app.media import delete_experiment, run_startup_cleanup, store_original, sweep_orphan_files, validate_image
from conftest import OCTET_HEADERS, make_jpeg, media_files, upload


@pytest.fixture
def conn(client, settings):  # client fixture has run startup, so the schema exists
    connection = connect(settings.db_path)
    yield connection
    connection.close()


def days_ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="milliseconds")


def add_run(conn, media_id: str) -> str:
    run_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO detection_runs VALUES (?, ?, 'YOLOX-S', 'sha', '{}', '[]', 0, 1.0, ?)",
        (run_id, media_id, utc_now()),
    )
    return run_id


def add_experiment(conn, settings, original_id: str, baseline_run_id: str, status: str, created_at: str) -> dict:
    """Insert a derived image (with real files), its run and the experiment row."""
    derived_id = uuid.uuid4().hex
    names = (f"{derived_id}.png", f"{derived_id}.preview.jpg")
    for name in names:
        (settings.media_dir / name).write_bytes(b"derived")
    conn.execute(
        "INSERT INTO media VALUES (?, 'derived', ?, 'derived.png', ?, ?, 'png', 64, 48, 7, ?, ?)",
        (derived_id, original_id, names[0], names[1], hashlib.sha256(b"derived").hexdigest(), created_at),
    )
    experiment_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO experiments VALUES (?, ?, ?, ?, 'blur', '{\"value\": 2.0}', ?, ?, ?, NULL, ?, ?)",
        (
            experiment_id, status, original_id, derived_id, baseline_run_id, add_run(conn, derived_id),
            json.dumps(compare([], [])),
            created_at, created_at if status == "saved" else None,
        ),
    )
    return {"id": experiment_id, "derived_id": derived_id, "files": names}


def exists(conn, table: str, row_id: str) -> bool:
    return conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (row_id,)).fetchone() is not None


def original_files(original: dict) -> list[str]:
    return [f"{original['id']}.jpg", f"{original['id']}.preview.jpg"]


def test_save_between_candidate_scan_and_cleanup_delete_keeps_experiment(client, conn, settings, monkeypatch):
    original = upload(client, make_jpeg()).json()
    draft = add_experiment(conn, settings, original["id"], add_run(conn, original["id"]), "draft", days_ago(2))

    def save_before_delete(connection, config, experiment_id, **kwargs):
        # The API uses a separate connection after cleanup has already selected the old draft.
        response = client.patch(f"/api/experiments/{experiment_id}", json={"status": "saved"})
        assert response.status_code == 200
        return delete_experiment(connection, config, experiment_id, **kwargs)

    monkeypatch.setattr(media_module, "delete_experiment", save_before_delete)
    assert run_startup_cleanup(conn, settings)["drafts"] == 0
    assert client.get(f"/api/experiments/{draft['id']}").json()["status"] == "saved"
    assert set(original_files(original)) | set(draft["files"]) <= set(media_files(settings))


@pytest.mark.parametrize(
    ("failed_query", "expected"),
    [
        ("SELECT id FROM experiments WHERE status", {"drafts": 0, "uploads": 1, "orphan_files": 1}),
        ("SELECT id FROM media m WHERE kind", {"drafts": 1, "uploads": 0, "orphan_files": 1}),
        ("SELECT stored_name, preview_name FROM media", {"drafts": 1, "uploads": 1, "orphan_files": 0}),
    ],
)
def test_cleanup_phase_query_failure_does_not_block_other_phases(client, conn, settings, failed_query, expected):
    original = upload(client, make_jpeg()).json()
    add_experiment(conn, settings, original["id"], add_run(conn, original["id"]), "draft", days_ago(2))
    stale_upload = upload(client, make_jpeg(80, 60)).json()
    conn.execute("UPDATE media SET created_at = ? WHERE id = ?", (days_ago(2), stale_upload["id"]))
    orphan = settings.media_dir / f"{'a' * 32}.jpg"
    orphan.write_bytes(b"orphan")
    old = time.time() - settings.orphan_grace_seconds - 10
    os.utime(orphan, (old, old))

    class FailingConnection:
        @property
        def in_transaction(self):
            return conn.in_transaction

        def execute(self, sql, parameters=()):
            if sql == failed_query or (failed_query.startswith("SELECT id") and sql.startswith(failed_query)):
                raise sqlite3.OperationalError("simulated candidate query failure")
            return conn.execute(sql, parameters)

    assert run_startup_cleanup(FailingConnection(), settings) == expected
    assert orphan.exists() == (expected["orphan_files"] == 0)


# --- Required deletion and retention sequence (spec 3.6.4) -------------------


def test_shared_original_survives_until_last_experiment_is_deleted(client, conn, settings):
    # 1. Two saved experiments on the same original and the same baseline run.
    original = upload(client, make_jpeg()).json()
    baseline = add_run(conn, original["id"])
    first = add_experiment(conn, settings, original["id"], baseline, "saved", utc_now())
    second = add_experiment(conn, settings, original["id"], baseline, "saved", utc_now())

    # 2. Delete one.
    assert delete_experiment(conn, settings, first["id"]) is True

    # 3. The other still has its original, preview, baseline and own data.
    assert not exists(conn, "experiments", first["id"])
    assert not exists(conn, "media", first["derived_id"])
    assert exists(conn, "experiments", second["id"])
    assert exists(conn, "media", original["id"])
    assert exists(conn, "detection_runs", baseline)
    assert exists(conn, "media", second["derived_id"])
    files = media_files(settings)
    assert set(original_files(original)) <= set(files)
    assert set(second["files"]) <= set(files)
    assert not set(first["files"]) & set(files)
    assert client.get(f"/api/media/{original['id']}/preview").status_code == 200

    # 4. Deleting the last experiment removes the original and its baseline.
    assert delete_experiment(conn, settings, second["id"]) is True
    assert not exists(conn, "media", original["id"])
    assert not exists(conn, "detection_runs", baseline)
    assert media_files(settings) == []


def test_startup_cleanup_removes_only_eligible_items(client, conn, settings):
    # 5. Saved experiment (old), old draft, old unsaved upload, recent upload.
    kept_original = upload(client, make_jpeg()).json()
    kept_baseline = add_run(conn, kept_original["id"])
    saved = add_experiment(conn, settings, kept_original["id"], kept_baseline, "saved", days_ago(5))
    old_draft = add_experiment(conn, settings, kept_original["id"], kept_baseline, "draft", days_ago(2))

    stale_upload = upload(client, make_jpeg(80, 60)).json()
    recent_upload = upload(client, make_jpeg(90, 70)).json()
    conn.execute("UPDATE media SET created_at = ? WHERE id IN (?, ?)", (days_ago(2), kept_original["id"], stale_upload["id"]))

    summary = run_startup_cleanup(conn, settings)

    assert summary["drafts"] == 1 and summary["uploads"] == 1
    assert not exists(conn, "experiments", old_draft["id"])
    assert exists(conn, "experiments", saved["id"])
    assert exists(conn, "media", kept_original["id"])  # still used by the saved experiment
    assert exists(conn, "detection_runs", kept_baseline)
    assert not exists(conn, "media", stale_upload["id"])
    assert exists(conn, "media", recent_upload["id"])  # younger than 24 h
    remaining = set(media_files(settings))
    assert set(original_files(kept_original)) | set(saved["files"]) <= remaining
    assert not set(original_files(stale_upload)) & remaining


def test_reference_hash_and_history_survive_source_deletion(client, conn, settings):
    # 6. A reference registered from an upload outlives the upload.
    data = make_jpeg()
    source = upload(client, data).json()
    reference = client.post("/api/integrity/references", json={"label": "Trusted", "media_id": source["id"]}).json()
    client.post(f"/api/integrity/references/{reference['id']}/verify", content=data, headers=OCTET_HEADERS)
    conn.execute("UPDATE media SET created_at = ? WHERE id = ?", (days_ago(2), source["id"]))

    run_startup_cleanup(conn, settings)

    assert not exists(conn, "media", source["id"])
    detail = client.get(f"/api/integrity/references/{reference['id']}").json()
    assert detail["sha256"] == hashlib.sha256(data).hexdigest()
    assert detail["source_media_id"] is None
    assert [check["result"] for check in detail["checks"]] == ["match"]


def test_file_deletion_failure_keeps_database_consistent_and_is_swept_later(client, conn, settings, monkeypatch):
    # 7. A file that cannot be deleted does not break the transaction.
    original = upload(client, make_jpeg()).json()
    baseline = add_run(conn, original["id"])
    experiment = add_experiment(conn, settings, original["id"], baseline, "saved", utc_now())
    stuck = experiment["files"][0]

    real_unlink = Path.unlink

    def failing_unlink(path: Path, missing_ok: bool = False) -> None:
        if path.name == stuck:
            raise PermissionError("simulated")
        real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", failing_unlink)
    assert delete_experiment(conn, settings, experiment["id"]) is True
    monkeypatch.undo()

    assert not exists(conn, "experiments", experiment["id"])
    assert not exists(conn, "media", original["id"])
    assert media_files(settings) == [stuck]  # left behind on disk only

    old = time.time() - settings.orphan_grace_seconds - 10
    os.utime(settings.media_dir / stuck, (old, old))
    assert sweep_orphan_files(conn, settings) == 1
    assert media_files(settings) == []


# --- Further safeguards ------------------------------------------------------


def test_restrict_foreign_keys_block_unsafe_direct_deletes(client, conn, settings):
    original = upload(client, make_jpeg()).json()
    baseline = add_run(conn, original["id"])
    add_experiment(conn, settings, original["id"], baseline, "saved", utc_now())
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM media WHERE id = ?", (original["id"],))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM detection_runs WHERE id = ?", (baseline,))


def test_delete_unknown_experiment_returns_false(client, conn, settings):
    assert delete_experiment(conn, settings, uuid.uuid4().hex) is False


def test_orphan_sweep_keeps_young_files(client, conn, settings):
    (settings.media_dir / ".tmp-inprogress").write_bytes(b"partial upload")
    assert sweep_orphan_files(conn, settings) == 0
    assert media_files(settings) == [".tmp-inprogress"]


# --- Storage failures leave nothing behind (spec 3.6.2) ----------------------


def assert_nothing_stored(conn, settings) -> None:
    assert media_files(settings) == []
    assert conn.execute("SELECT COUNT(*) FROM media").fetchone()[0] == 0
    assert not conn.in_transaction


def test_failed_database_write_leaves_no_files(client, conn, settings, monkeypatch):
    image = validate_image(make_jpeg(), "photo.jpg", settings)
    monkeypatch.setattr(media_module, "utc_now", lambda: None)  # violates NOT NULL inside the transaction
    with pytest.raises(sqlite3.IntegrityError):
        store_original(conn, settings, image, "photo.jpg")
    assert_nothing_stored(conn, settings)


def test_preview_generation_failure_removes_first_temporary_file(client, conn, settings, monkeypatch):
    image = validate_image(make_jpeg(), "photo.jpg", settings)

    def broken_preview(*_):
        raise RuntimeError("simulated encoder failure")

    monkeypatch.setattr(media_module, "make_preview", broken_preview)
    with pytest.raises(RuntimeError):
        store_original(conn, settings, image, "photo.jpg")
    assert_nothing_stored(conn, settings)


def test_partial_second_temporary_write_is_removed(client, conn, settings, monkeypatch):
    image = validate_image(make_jpeg(), "photo.jpg", settings)
    real_open = Path.open
    temp_opens = []

    class DiskFullWriter:
        def __init__(self, file):
            self.file = file

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            self.file.close()
            return False

        def write(self, data):
            self.file.write(data[:10])  # some bytes reach the disk first
            raise OSError("simulated disk full")

    def flaky_open(path: Path, mode="r", *args, **kwargs):
        file = real_open(path, mode, *args, **kwargs)
        if path.name.startswith(".tmp-"):
            temp_opens.append(path)
            if len(temp_opens) == 2:
                return DiskFullWriter(file)
        return file

    monkeypatch.setattr(Path, "open", flaky_open)
    with pytest.raises(OSError, match="disk full"):
        store_original(conn, settings, image, "photo.jpg")
    monkeypatch.undo()
    assert len(temp_opens) == 2
    assert_nothing_stored(conn, settings)


def test_final_placement_failure_removes_renamed_and_temporary_files(client, conn, settings, monkeypatch):
    image = validate_image(make_jpeg(), "photo.jpg", settings)
    real_replace = Path.replace
    calls = []

    def failing_second_replace(path: Path, target):
        calls.append(path)
        if len(calls) == 2:
            raise OSError("simulated rename failure")
        return real_replace(path, target)

    monkeypatch.setattr(Path, "replace", failing_second_replace)
    with pytest.raises(OSError, match="rename failure"):
        store_original(conn, settings, image, "photo.jpg")
    monkeypatch.undo()
    assert len(calls) == 2  # the first file had already been given its final name
    assert_nothing_stored(conn, settings)


# --- Transaction helper ------------------------------------------------------


def test_commit_failure_rolls_back_and_leaves_connection_usable(client, conn):
    with pytest.raises(sqlite3.IntegrityError):
        with transaction(conn):
            conn.execute("PRAGMA defer_foreign_keys = ON")  # FK checked at COMMIT, so COMMIT fails
            add_run(conn, "0123456789abcdef0123456789abcdef")  # no such media
    assert not conn.in_transaction
    assert conn.execute("SELECT COUNT(*) FROM detection_runs").fetchone()[0] == 0
    with transaction(conn):  # a new transaction can start
        pass


def test_rollback_failure_does_not_mask_original_error():
    class RollbackFails:
        in_transaction = True

        def execute(self, sql):
            if sql == "ROLLBACK":
                raise sqlite3.OperationalError("simulated rollback failure")

    with pytest.raises(ValueError, match="original"):
        with transaction(RollbackFails()):
            raise ValueError("original")


def test_orphan_sweep_cannot_overlap_writer_before_commit(conn, settings, monkeypatch):
    """A second connection cannot snapshot or delete an aged in-flight upload."""
    original_write = media_module._write_temp
    other = connect(settings.db_path)
    other.execute("PRAGMA busy_timeout = 0")
    observed = []

    def write_aged_temp(config, data):
        path = original_write(config, data)
        old = time.time() - config.orphan_grace_seconds - 10
        os.utime(path, (old, old))
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            sweep_orphan_files(other, config)
        assert path.exists()
        observed.append(path.name)
        return path

    monkeypatch.setattr(media_module, "_write_temp", write_aged_temp)
    try:
        image = validate_image(make_jpeg(), "photo.jpg", settings)
        row = store_original(conn, settings, image, "photo.jpg")
        assert len(observed) == 2
        assert sweep_orphan_files(other, settings) == 0
        assert set(original_files(row)) <= set(media_files(settings))
        assert exists(other, "media", row["id"])
    finally:
        other.close()
