import sqlite3
from typing import Annotated
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, Query, Request

from ..integrity import create_reference, get_reference, hash_stream, list_checks, list_references, record_check
from ..media import sanitise_display_name
from ..schemas import IntegrityCheck, Reference, ReferenceCreate, ReferenceDetail, VerificationResult
from ..web import get_conn, require_content_type

router = APIRouter(prefix="/api/integrity/references", tags=["integrity"])

Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


@router.post("", status_code=201)
def register_reference(body: ReferenceCreate, conn: Conn) -> Reference:
    media_id = body.media_id.hex if body.media_id else None
    return Reference(**dict(create_reference(conn, body.label, media_id, body.sha256)))


@router.get("")
def read_references(conn: Conn) -> list[Reference]:
    return [Reference(**dict(row)) for row in list_references(conn)]


@router.get("/{reference_id}")
def read_reference(reference_id: UUID, conn: Conn) -> ReferenceDetail:
    reference = get_reference(conn, reference_id.hex)
    checks = [IntegrityCheck(**dict(row)) for row in list_checks(conn, reference["id"])]
    return ReferenceDetail(**dict(reference), checks=checks)


@router.post("/{reference_id}/verify")
async def verify_file(
    reference_id: UUID,
    request: Request,
    conn: Conn,
    filename: Annotated[str | None, Query(max_length=255)] = None,
) -> VerificationResult:
    """Hash any file (raw body) as it arrives and compare with the reference. The file is never stored.

    The handler is async so the body can be streamed into the hash; the
    blocking SQLite calls run in a worker thread to keep the event loop free.
    """
    require_content_type(request, {"application/octet-stream"})
    reference = await anyio.to_thread.run_sync(get_reference, conn, reference_id.hex)
    candidate_sha256, size = await hash_stream(request.stream())
    check = await anyio.to_thread.run_sync(
        record_check, conn, reference, sanitise_display_name(filename), candidate_sha256, size
    )
    return VerificationResult(
        check_id=check["id"],
        result=check["result"],
        reference_sha256=reference["sha256"],
        candidate_sha256=candidate_sha256,
        candidate_size=size,
    )
