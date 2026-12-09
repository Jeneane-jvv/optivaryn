"""Media validation, storage, previews, deletion and retention.

Design references: FR01–FR03, FR11–FR12 and sections 3.6.2–3.6.3 and 3.8.

The database is the source of truth. Files are written under temporary names
first and only given their final names inside the database transaction that
records them; anything left behind by a crash is removed by the orphan sweep.
"""

import hashlib
import io
import logging
import re
import sqlite3
import time
import uuid
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .config import Settings
from .db import transaction, utc_now
from .errors import ApiError

logger = logging.getLogger("optivaryn")

_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_HEIF_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif")
_EXTENSIONS = {"jpeg": {".jpg", ".jpeg", ".jpe"}, "png": {".png"}}
_STORED_SUFFIX = {"jpeg": ".jpg", "png": ".png"}
_STORED_NAME = re.compile(r"^[0-9a-f]{32}(\.preview\.jpg|\.jpg|\.png)$")
_TEMP_PREFIX = ".tmp-"


@dataclass(frozen=True)
class ValidatedImage:
    """An upload that passed every check, plus its canonical (oriented) form."""

    data: bytes
    format: str
    canonical: Image.Image  # see to_canonical

    @property
    def width(self) -> int:
        return self.canonical.width

    @property
    def height(self) -> int:
        return self.canonical.height


# --- Validation (FR01, FR02) -------------------------------------------------


def detect_format(data: bytes) -> str:
    if data.startswith(_JPEG_MAGIC):
        return "jpeg"
    if data.startswith(_PNG_MAGIC):
        return "png"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS:
        raise ApiError(
            415, "UNSUPPORTED_FORMAT",
            "HEIC/HEIF images are not supported. Export the photo as JPEG and upload it again.",
        )
    raise ApiError(415, "UNSUPPORTED_FORMAT", "Only JPEG and PNG images are supported.")


def check_extension(display_name: str, image_format: str) -> None:
    suffix = Path(display_name).suffix.lower()
    if suffix and suffix not in _EXTENSIONS[image_format]:
        raise ApiError(
            422, "FORMAT_MISMATCH",
            f"The file name ends in '{suffix}' but the content is {image_format.upper()}.",
        )


def validate_image(data: bytes, display_name: str, settings: Settings) -> ValidatedImage:
    """Validate an upload and return its canonical image.

    Order matters: cheap checks first, and the full decode only after the
    header-declared size is known to be within limits (decompression bombs).
    """
    if not data:
        raise ApiError(422, "VALIDATION_ERROR", "The uploaded file is empty.")
    image_format = detect_format(data)
    check_extension(display_name, image_format)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data), formats=[image_format.upper()])  # allow only validated format
            width, height = image.size
            _check_dimensions(width, height, settings)
            image.load()  # full decode
            canonical = to_canonical(image)
    except ApiError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ApiError(422, "DIMENSIONS_OUT_OF_RANGE", _dimension_message(settings)) from None
    except Exception:
        raise ApiError(422, "CORRUPTED_IMAGE", "The image could not be decoded. It may be corrupted.") from None
    return ValidatedImage(data=data, format=image_format, canonical=canonical)


def to_canonical(image: Image.Image) -> Image.Image:
    """Oriented RGB image used for previews, transformations and inference.

    Transparent areas are flattened onto white, so every consumer sees the
    same pixels a viewer would (plain RGB conversion exposes whatever colour
    happens to be stored under fully transparent pixels).
    """
    oriented = ImageOps.exif_transpose(image)
    # Pillow's RGB conversion clips 16-bit grayscale samples above 255.
    # Scale the full unsigned PNG range (not the image's observed min/max).
    if oriented.mode in ("I", "I;16", "I;16L", "I;16B", "I;16N"):
        samples = np.asarray(oriented)
        # Divide by 257 to map 0..65535 onto 0..255, with nearest rounding.
        gray = ((samples.astype(np.uint32) + 128) // 257).astype(np.uint8)
        transparent = oriented.info.get("transparency")
        if isinstance(transparent, int):
            gray[samples == transparent] = 255
        return Image.fromarray(gray).convert("RGB")
    if oriented.mode in ("RGBA", "LA", "PA") or "transparency" in oriented.info:
        rgba = oriented.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(white, rgba).convert("RGB")
    return oriented.convert("RGB")


def _check_dimensions(width: int, height: int, settings: Settings) -> None:
    within = (
        settings.min_dimension <= width <= settings.max_dimension
        and settings.min_dimension <= height <= settings.max_dimension
        and width * height <= settings.max_pixels
    )
    if not within:
        raise ApiError(422, "DIMENSIONS_OUT_OF_RANGE", _dimension_message(settings))


def _dimension_message(settings: Settings) -> str:
    return (
        f"Image dimensions must be between {settings.min_dimension}x{settings.min_dimension} and "
        f"{settings.max_dimension}x{settings.max_dimension} pixels."
    )


def sanitise_display_name(name: str | None) -> str:
    """Keep a short, printable base name for display. Never used in paths."""
    base = re.split(r"[\\/]", name or "")[-1]
    cleaned = "".join(ch for ch in base if ch.isprintable()).strip()[:255]
    return cleaned or "upload"


# --- Previews ----------------------------------------------------------


def make_preview(canonical: Image.Image, settings: Settings) -> bytes:
    """Oriented, downscaled JPEG without any metadata (no EXIF, no ICC)."""
    preview = canonical.copy()
    preview.info.clear()
    preview.thumbnail((settings.preview_max_edge, settings.preview_max_edge), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    preview.save(buffer, format="JPEG", quality=settings.preview_jpeg_quality)
    return buffer.getvalue()


# --- Storage -----------------------------------------------------------------


def media_path(settings: Settings, stored_name: str) -> Path:
    """Resolve a stored file name inside the media directory, refusing anything else."""
    if not _STORED_NAME.fullmatch(stored_name):
        raise ValueError(f"Invalid stored name: {stored_name!r}")
    media_dir = settings.media_dir.resolve()
    path = (media_dir / stored_name).resolve()
    if path.parent != media_dir:
        raise ValueError(f"Path escapes media directory: {stored_name!r}")
    return path


def _write_temp(settings: Settings, data: bytes) -> Path:
    """Write a new temporary file; a partially written file is removed on failure."""
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    path = settings.media_dir / f"{_TEMP_PREFIX}{uuid.uuid4().hex}"
    try:
        with path.open("xb") as f:
            f.write(data)
    except BaseException:
        _unlink_quietly(path)
        raise
    return path


def _unlink_quietly(path: Path) -> None:
    """Best-effort cleanup that never hides the error being handled."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove %s; the orphan sweep will retry.", path.name)


def commit_with_files(
    conn: sqlite3.Connection,
    settings: Settings,
    files: list[tuple[str, bytes]],
    write_rows: Callable[[sqlite3.Connection], None],
) -> None:
    """Store files and database rows all-or-nothing (spec 3.6.2).

    Temporary writes, row inserts and final renames share a SQLite write lock
    with the orphan sweep. On failure the transaction rolls back and every
    file written is removed.
    """
    finals = [media_path(settings, name) for name, _ in files]
    temps: list[Path] = []
    renamed: list[Path] = []
    try:
        with transaction(conn):
            for _, data in files:
                temps.append(_write_temp(settings, data))
            write_rows(conn)
            for temp, final in zip(temps, finals):
                temp.replace(final)
                renamed.append(final)
    except BaseException:
        for path in temps + renamed:
            _unlink_quietly(path)
        raise


def media_row(
    kind: str, parent_id: str | None, display_name: str, image_format: str, width: int, height: int, data: bytes
) -> dict:
    media_id = uuid.uuid4().hex
    return {
        "id": media_id,
        "kind": kind,
        "parent_id": parent_id,
        "display_name": display_name,
        "stored_name": media_id + _STORED_SUFFIX[image_format],
        "preview_name": media_id + ".preview.jpg",
        "format": image_format,
        "width": width,
        "height": height,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "created_at": utc_now(),
    }


def insert_media(conn: sqlite3.Connection, row: dict) -> None:
    conn.execute(
        "INSERT INTO media (id, kind, parent_id, display_name, stored_name, preview_name, format,"
        " width, height, size_bytes, sha256, created_at)"
        " VALUES (:id, :kind, :parent_id, :display_name, :stored_name, :preview_name, :format,"
        " :width, :height, :size_bytes, :sha256, :created_at)",
        row,
    )


def store_original(conn: sqlite3.Connection, settings: Settings, image: ValidatedImage, display_name: str) -> dict:
    """Persist the exact uploaded bytes plus a preview."""
    row = media_row("original", None, display_name, image.format, image.width, image.height, image.data)
    preview = make_preview(image.canonical, settings)
    commit_with_files(
        conn, settings, [(row["stored_name"], image.data), (row["preview_name"], preview)],
        lambda c: insert_media(c, row),
    )
    return row


def load_canonical(settings: Settings, row: sqlite3.Row) -> Image.Image:
    """Decode a stored (already validated) image into its canonical form."""
    with Image.open(media_path(settings, row["stored_name"]), formats=["JPEG", "PNG"]) as image:
        image.load()
        return to_canonical(image)


def get_media(conn: sqlite3.Connection, media_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Media not found.")
    return row


# --- Deletion (spec 3.6.2) ----------------------------------------------


def _media_files(row: sqlite3.Row) -> list[str]:
    return [row["stored_name"], row["preview_name"]]


def _delete_media_rows(conn: sqlite3.Connection, media_id: str) -> list[str]:
    """Delete one media row and its detection runs. Caller holds the transaction."""
    row = conn.execute("SELECT stored_name, preview_name FROM media WHERE id = ?", (media_id,)).fetchone()
    if row is None:
        return []
    conn.execute("DELETE FROM detection_runs WHERE media_id = ?", (media_id,))
    conn.execute("DELETE FROM media WHERE id = ?", (media_id,))
    return _media_files(row)


def _delete_original_if_unreferenced(conn: sqlite3.Connection, original_id: str) -> list[str]:
    """Remove an original (and any leftover derived children) if no experiment uses it.

    integrity_references.source_media_id becomes NULL via ON DELETE SET NULL,
    so trusted reference hashes and their check history are kept.
    """
    in_use = conn.execute("SELECT 1 FROM experiments WHERE original_media_id = ? LIMIT 1", (original_id,)).fetchone()
    if in_use:
        return []
    files: list[str] = []
    children = conn.execute("SELECT id FROM media WHERE parent_id = ?", (original_id,)).fetchall()
    for child in children:
        files += _delete_media_rows(conn, child["id"])
    files += _delete_media_rows(conn, original_id)
    return files


def remove_files(settings: Settings, names: list[str]) -> None:
    """Delete files after a successful commit. Failures are left for the orphan sweep."""
    for name in names:
        try:
            media_path(settings, name).unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not delete media file %s; the orphan sweep will retry.", name)


def delete_experiment(
    conn: sqlite3.Connection, settings: Settings, experiment_id: str, *, draft_before: str | None = None
) -> bool:
    """Delete one experiment without invalidating data shared with others."""
    with transaction(conn):
        exp = conn.execute("SELECT * FROM experiments WHERE id = ?", (experiment_id,)).fetchone()
        if exp is None or (
            draft_before is not None and (exp["status"] != "draft" or exp["created_at"] >= draft_before)
        ):
            return False
        conn.execute("DELETE FROM experiments WHERE id = ?", (experiment_id,))
        # Exclusively owned (UNIQUE): the derived image and its experiment run.
        files = _delete_media_rows(conn, exp["derived_media_id"])
        # Shared: the baseline run and the original.
        baseline_in_use = conn.execute(
            "SELECT 1 FROM experiments WHERE baseline_run_id = ? LIMIT 1", (exp["baseline_run_id"],)
        ).fetchone()
        if not baseline_in_use:
            conn.execute("DELETE FROM detection_runs WHERE id = ?", (exp["baseline_run_id"],))
        files += _delete_original_if_unreferenced(conn, exp["original_media_id"])
    remove_files(settings, files)
    return True


# --- Startup retention (spec 3.6.3) -------------------------------------


def run_startup_cleanup(conn: sqlite3.Connection, settings: Settings) -> dict[str, int]:
    """Remove eligible drafts, unsaved uploads and orphaned files.

    Saved experiments and everything they reference are never eligible.
    Each phase establishes eligibility independently before removing anything.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=settings.retention_hours)).isoformat(timespec="milliseconds")
    phases = {
        "drafts": lambda: _clean_expired_drafts(conn, settings, cutoff),
        "uploads": lambda: _clean_expired_uploads(conn, settings, cutoff),
        "orphan_files": lambda: sweep_orphan_files(conn, settings),
    }
    summary = dict.fromkeys(phases, 0)
    for name, clean in phases.items():
        try:
            summary[name] = clean()
        except (sqlite3.Error, OSError):
            logger.exception("Retention: cleanup phase %s failed", name)
    logger.info("Startup cleanup: %s", summary)
    return summary


def _clean_expired_drafts(conn: sqlite3.Connection, settings: Settings, cutoff: str) -> int:
    drafts = conn.execute(
        "SELECT id FROM experiments WHERE status = 'draft' AND created_at < ?", (cutoff,)
    ).fetchall()
    removed = 0
    for draft in drafts:
        try:
            removed += delete_experiment(conn, settings, draft["id"], draft_before=cutoff)
        except sqlite3.Error:
            logger.exception("Retention: could not delete draft experiment %s", draft["id"])
    return removed


def _clean_expired_uploads(conn: sqlite3.Connection, settings: Settings, cutoff: str) -> int:
    uploads = conn.execute(
        "SELECT id FROM media m WHERE kind = 'original' AND created_at < ?"
        " AND NOT EXISTS (SELECT 1 FROM experiments e WHERE e.original_media_id = m.id)",
        (cutoff,),
    ).fetchall()
    removed = 0
    for upload in uploads:
        try:
            with transaction(conn):
                files = _delete_original_if_unreferenced(conn, upload["id"])
            remove_files(settings, files)
            removed += bool(files)
        except sqlite3.Error:
            logger.exception("Retention: could not delete unsaved upload %s", upload["id"])

    return removed


def sweep_orphan_files(conn: sqlite3.Connection, settings: Settings) -> int:
    """Delete files in the media directory that no database row references.

    Take the same SQLite write lock as commit_with_files before taking the
    reference snapshot, and hold it through deletion. The grace period also
    preserves recent leftovers; it is not relied on to synchronise writers.
    """
    if not settings.media_dir.is_dir():
        return 0
    removed = 0
    with transaction(conn):
        referenced = set()
        for row in conn.execute("SELECT stored_name, preview_name FROM media"):
            referenced.update(_media_files(row))
        threshold = time.time() - settings.orphan_grace_seconds
        for path in settings.media_dir.iterdir():
            if path.name in referenced or not path.is_file():
                continue
            try:
                if path.stat().st_mtime <= threshold:
                    path.unlink()
                    removed += 1
            except OSError:
                logger.warning("Orphan sweep could not remove %s", path.name)
    return removed
