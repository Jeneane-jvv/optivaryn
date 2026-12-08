"""SHA-256 references and verification (FR08, FR09, AC05)."""

import hashlib
import sqlite3
import threading

import pytest

from app import integrity as integrity_module
from app.db import connect
from app.errors import ApiError
from app.integrity import create_reference
from app.routers import integrity as integrity_router
from conftest import OCTET_HEADERS, make_jpeg, media_files, upload


def error_code(response) -> str:
    return response.json()["error"]["code"]


def register(client, **body):
    return client.post("/api/integrity/references", json=body)


def verify(client, reference_id: str, data: bytes, filename: str = "candidate.bin", headers=OCTET_HEADERS):
    return client.post(
        f"/api/integrity/references/{reference_id}/verify",
        content=data,
        headers=headers,
        params={"filename": filename},
    )


def test_reference_from_media_uses_original_byte_hash(client):
    data = make_jpeg()
    media = upload(client, data).json()
    response = register(client, label="Camera 1 export", media_id=media["id"])
    assert response.status_code == 201
    reference = response.json()
    assert reference["sha256"] == hashlib.sha256(data).hexdigest()
    assert reference["source_media_id"] == media["id"]
    assert reference["label"] == "Camera 1 export"


def test_identical_bytes_match_and_one_byte_change_mismatches(client, settings):
    data = make_jpeg()
    media = upload(client, data).json()
    reference = register(client, label="Trusted", media_id=media["id"]).json()
    files_before = media_files(settings)

    same = verify(client, reference["id"], data).json()
    assert same["result"] == "match"
    assert same["candidate_sha256"] == same["reference_sha256"]
    assert same["candidate_size"] == len(data)

    altered = bytearray(data)
    altered[len(altered) // 2] ^= 0x01
    different = verify(client, reference["id"], bytes(altered)).json()
    assert different["result"] == "mismatch"
    assert different["candidate_sha256"] == hashlib.sha256(bytes(altered)).hexdigest()

    assert media_files(settings) == files_before  # candidate files are never stored

    detail = client.get(f"/api/integrity/references/{reference['id']}").json()
    assert sorted(check["result"] for check in detail["checks"]) == ["match", "mismatch"]


def test_reference_from_pasted_hash_is_normalised_to_lowercase(client):
    digest = hashlib.sha256(b"hello").hexdigest()
    response = register(client, label="Pasted", sha256=digest.upper())
    assert response.status_code == 201
    assert response.json()["sha256"] == digest
    assert response.json()["source_media_id"] is None
    assert verify(client, response.json()["id"], b"hello").json()["result"] == "match"


def test_verify_accepts_any_file_type_and_empty_files(client):
    reference = register(client, label="Empty", sha256=hashlib.sha256(b"").hexdigest()).json()
    response = verify(client, reference["id"], b"")
    assert response.status_code == 200
    assert response.json()["result"] == "match"


def test_both_or_neither_source_rejected(client):
    media = upload(client, make_jpeg()).json()
    digest = hashlib.sha256(b"x").hexdigest()
    for response in (register(client, label="Both", media_id=media["id"], sha256=digest), register(client, label="Neither")):
        assert response.status_code == 422
        assert response.json()["error"]["message"] == "Provide exactly one of media_id or sha256."


def test_invalid_hash_and_labels_rejected(client):
    assert register(client, label="Short", sha256="abc123").status_code == 422
    assert register(client, label="Not hex", sha256="g" * 64).status_code == 422
    assert register(client, label="   ", sha256="a" * 64).status_code == 422
    assert register(client, label="x" * 121, sha256="a" * 64).status_code == 422
    assert register(client, label="ok", sha256="a" * 64, extra="field").status_code == 422


def test_reference_to_unknown_media_returns_404(client):
    response = register(client, label="Missing", media_id="0123456789abcdef0123456789abcdef")
    assert response.status_code == 404
    assert error_code(response) == "NOT_FOUND"


def test_verify_unknown_reference_returns_404(client):
    response = verify(client, "0123456789abcdef0123456789abcdef", b"data")
    assert response.status_code == 404


def test_verify_requires_octet_stream(client):
    reference = register(client, label="R", sha256="a" * 64).json()
    response = verify(client, reference["id"], b"data", headers={"Content-Type": "text/plain"})
    assert response.status_code == 415


def test_verify_oversize_rejected(client):
    reference = register(client, label="R", sha256="a" * 64).json()
    response = verify(client, reference["id"], b"\x00" * (10 * 1024 * 1024 + 1))
    assert response.status_code == 413
    assert client.get(f"/api/integrity/references/{reference['id']}").json()["checks"] == []


def test_source_media_cannot_be_deleted_between_lookup_and_insert(client, settings, monkeypatch):
    media = upload(client, make_jpeg()).json()
    conn = connect(settings.db_path)
    real_get_media = integrity_module.get_media
    observed = {}

    def get_media_while_another_writer_tries_to_delete(c, media_id):
        observed["in_transaction"] = c.in_transaction
        other = connect(settings.db_path)
        other.execute("PRAGMA busy_timeout = 0")
        try:
            other.execute("BEGIN IMMEDIATE")  # a concurrent deletion would need this lock
        except sqlite3.OperationalError as exc:
            observed["concurrent_writer"] = str(exc)
        finally:
            other.close()
        return real_get_media(c, media_id)

    monkeypatch.setattr(integrity_module, "get_media", get_media_while_another_writer_tries_to_delete)
    try:
        reference = create_reference(conn, "Trusted", media["id"], None)
    finally:
        conn.close()
    assert observed == {"in_transaction": True, "concurrent_writer": "database is locked"}
    assert reference["source_media_id"] == media["id"]


def test_unknown_source_media_rolls_back_cleanly(client, settings):
    conn = connect(settings.db_path)
    try:
        with pytest.raises(ApiError):
            create_reference(conn, "Missing", "0123456789abcdef0123456789abcdef", None)
        assert not conn.in_transaction
        assert conn.execute("SELECT COUNT(*) FROM integrity_references").fetchone()[0] == 0
    finally:
        conn.close()


def test_verify_runs_database_work_off_the_event_loop(client, monkeypatch):
    reference = register(client, label="R", sha256="a" * 64).json()
    threads = {}

    def spy(name, function):
        def wrapper(*args):
            threads[name] = threading.get_ident()
            return function(*args)

        return wrapper

    real_hash_stream = integrity_router.hash_stream

    async def hash_on_loop(chunks):
        threads["event_loop"] = threading.get_ident()
        return await real_hash_stream(chunks)

    monkeypatch.setattr(integrity_router, "get_reference", spy("get_reference", integrity_router.get_reference))
    monkeypatch.setattr(integrity_router, "record_check", spy("record_check", integrity_router.record_check))
    monkeypatch.setattr(integrity_router, "hash_stream", hash_on_loop)

    assert verify(client, reference["id"], b"data").status_code == 200
    assert threads["get_reference"] != threads["event_loop"]
    assert threads["record_check"] != threads["event_loop"]


def test_references_are_listed_newest_first(client):
    first = register(client, label="First", sha256="a" * 64).json()
    second = register(client, label="Second", sha256="b" * 64).json()
    listed = client.get("/api/integrity/references").json()
    assert [r["id"] for r in listed] == [second["id"], first["id"]]
