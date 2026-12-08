"""SHA-256 integrity references and verification (FR08, FR09).

A match means the candidate bytes are identical to the reference. A mismatch
means only that the bytes differ; it says nothing about how or why.
"""

import hashlib
import hmac
import sqlite3
import uuid
from collections.abc import AsyncIterator

from .db import transaction, utc_now
from .errors import ApiError
from .media import get_media


async def hash_stream(chunks: AsyncIterator[bytes]) -> tuple[str, int]:
    """Hash a request body as it arrives, without storing it."""
    digest = hashlib.sha256()
    size = 0
    async for chunk in chunks:
        digest.update(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


def create_reference(
    conn: sqlite3.Connection, label: str, media_id: str | None, sha256: str | None
) -> sqlite3.Row:
    reference_id = uuid.uuid4().hex
    with transaction(conn):
        # Looked up inside the write transaction (BEGIN IMMEDIATE holds the write
        # lock), so the media row cannot be deleted between lookup and insert.
        if media_id is not None:
            sha256 = get_media(conn, media_id)["sha256"]
        conn.execute(
            "INSERT INTO integrity_references (id, label, sha256, source_media_id, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (reference_id, label, sha256, media_id, utc_now()),
        )
    return get_reference(conn, reference_id)


def get_reference(conn: sqlite3.Connection, reference_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM integrity_references WHERE id = ?", (reference_id,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Integrity reference not found.")
    return row


def list_references(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM integrity_references ORDER BY created_at DESC, rowid DESC").fetchall()


def list_checks(conn: sqlite3.Connection, reference_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM integrity_checks WHERE reference_id = ? ORDER BY created_at DESC, rowid DESC", (reference_id,)
    ).fetchall()


def record_check(
    conn: sqlite3.Connection, reference: sqlite3.Row, candidate_name: str, candidate_sha256: str, size: int
) -> sqlite3.Row:
    result = "match" if hmac.compare_digest(reference["sha256"], candidate_sha256) else "mismatch"
    check_id = uuid.uuid4().hex
    with transaction(conn):
        conn.execute(
            "INSERT INTO integrity_checks"
            " (id, reference_id, candidate_name, candidate_sha256, candidate_size, result, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (check_id, reference["id"], candidate_name, candidate_sha256, size, result, utc_now()),
        )
    return conn.execute("SELECT * FROM integrity_checks WHERE id = ?", (check_id,)).fetchone()
