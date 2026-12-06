"""FastAPI entrypoint for Repo Manager."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api.branch_sync import router as branch_sync_router
from app.config import get_config_path, get_data_dir

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

# Repository sync routes require SQLAlchemy/APScheduler; degrade gracefully if running branch-sync-only
try:
    from app.api.routes import router as repo_api_router
    from app.models import init_db
    from app.sync.scheduler import shutdown_scheduler, start_scheduler

    _HAS_REPO_SYNC = True
except ImportError as exc:  # pragma: no cover
    logger.warning("Repository sync subsystem disabled (optional dependency missing: %s)", exc)
    repo_api_router = None
    _HAS_REPO_SYNC = False


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_data_dir().mkdir(parents=True, exist_ok=True)
    if _HAS_REPO_SYNC:
        init_db()
        config_path = get_config_path()
        if config_path.exists():
            try:
                start_scheduler()
            except Exception as e:
                logger.warning("Scheduler not started: %s", e)
    yield
    if _HAS_REPO_SYNC:
        shutdown_scheduler()


app = FastAPI(title="Repo Manager", version="1.2.0", lifespan=lifespan)
if repo_api_router is not None:
    app.include_router(repo_api_router)
app.include_router(branch_sync_router)

APP_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")


@app.get("/")
def dashboard(request: Request):
    return templates.TemplateResponse(request=request, name="index.html", context={})


@app.get("/health")
def health():
    return {"status": "ok", "app": "repo-manager", "repo_sync_enabled": _HAS_REPO_SYNC}
