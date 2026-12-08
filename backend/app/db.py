"""SQLite access with Python's built-in sqlite3 module.

Each request gets its own connection. Writes use explicit BEGIN IMMEDIATE
transactions so a multi-step change either fully happens or not at all.
"""

import logging
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
logger = logging.getLogger("optivaryn")


def connect(db_path: Path) -> sqlite3.Connection:
    # isolation_level=None: no implicit transactions; we open them explicitly.
    # check_same_thread=False: FastAPI may run a request's dependency and its
    # handler on different worker threads; the connection is never shared
    # between requests.
    conn = sqlite3.connect(db_path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Generator[sqlite3.Connection]:
    """BEGIN IMMEDIATE ... COMMIT; any failure, including in COMMIT itself, rolls back.

    The original exception is always the one raised: a failing ROLLBACK is
    logged, not allowed to replace it.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        _rollback_quietly(conn)
        raise


@contextmanager
def read_snapshot(conn: sqlite3.Connection) -> Generator[sqlite3.Connection]:
    """Several SELECTs that must all see the same committed database state.

    In WAL mode a deferred transaction reads from one snapshot, fixed at its
    first read, until it ends. Writers are not blocked and their commits stay
    invisible to it, so related rows cannot disappear between two reads.
    """
    conn.execute("BEGIN DEFERRED")
    try:
        yield conn
    finally:
        _rollback_quietly(conn)  # nothing was written; ending the read is all that is needed


def _rollback_quietly(conn: sqlite3.Connection) -> None:
    if conn.in_transaction:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            logger.exception("ROLLBACK failed after an earlier error")


def utc_now() -> str:
    """Current time as a sortable ISO-8601 UTC string."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
