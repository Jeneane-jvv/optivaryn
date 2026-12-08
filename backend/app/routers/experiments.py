import sqlite3
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from ..config import Settings
from ..db import connect
from ..errors import ApiError
from ..experiments import create_experiment, get_experiment, list_saved_experiments, save_experiment
from ..media import delete_experiment
from ..schemas import Experiment, ExperimentCreate, ExperimentPage, ExperimentUpdate
from ..web import UploadGate, get_conn, get_settings, require_detector

router = APIRouter(prefix="/api/experiments", tags=["experiments"])

Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


@router.post("", status_code=201)
async def run_experiment(body: ExperimentCreate, request: Request) -> Experiment:
    """Transform a copy of an original image, detect on both and compare. Creates a draft."""
    detector = require_detector(request)
    settings: Settings = request.app.state.settings
    gate: UploadGate = request.app.state.upload_gate

    def work() -> dict:
        conn = connect(settings.db_path)
        try:
            return create_experiment(
                conn, settings, detector, body.media_id.hex, body.transform.type, body.transform.value
            )
        finally:
            conn.close()

    async with gate.admit():
        experiment = await gate.run_exclusive(work)
    return Experiment(**experiment)


@router.get("")
def read_experiments(
    conn: Conn,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
) -> ExperimentPage:
    """Saved experiments, newest first."""
    return ExperimentPage(**list_saved_experiments(conn, limit, offset))


@router.get("/{experiment_id}")
def read_experiment(experiment_id: UUID, conn: Conn) -> Experiment:
    return Experiment(**get_experiment(conn, experiment_id.hex))


@router.patch("/{experiment_id}")
def update_experiment(experiment_id: UUID, body: ExperimentUpdate, conn: Conn) -> Experiment:
    return Experiment(**save_experiment(conn, experiment_id.hex, body.notes))


@router.delete("/{experiment_id}", status_code=204)
def remove_experiment(
    experiment_id: UUID, conn: Conn, settings: Annotated[Settings, Depends(get_settings)]
) -> Response:
    if not delete_experiment(conn, settings, experiment_id.hex):
        raise ApiError(404, "NOT_FOUND", "Experiment not found.")
    return Response(status_code=204)
