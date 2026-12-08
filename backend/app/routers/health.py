from fastapi import APIRouter, Request

from ..config import DEMO_FILE, MODEL_SHA256
from ..detection import MODEL_NAME
from ..schemas import HealthStatus, ModelStatus

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health(request: Request) -> HealthStatus:
    loaded = request.app.state.detector is not None
    frontend_dir = request.app.state.settings.frontend_dir
    demo_available = False
    if frontend_dir is not None and (frontend_dir / "index.html").is_file():
        demo = (frontend_dir / DEMO_FILE).resolve()
        demo_available = demo.is_relative_to(frontend_dir.resolve()) and demo.is_file()
    return HealthStatus(
        status="ok",
        model=ModelStatus(name=MODEL_NAME, sha256=MODEL_SHA256, loaded=loaded),
        demo_available=demo_available,
    )
