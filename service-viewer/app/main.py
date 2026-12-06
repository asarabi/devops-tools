import os

from fastapi import FastAPI, Query, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .api.docker import prometheus_response, router as docker_router
from .api.services import router as services_router
from .core.config import BASE_DIR, get_current_user, is_docker_only

app = FastAPI(
    title="Service Viewer",
    description="Dedicated lightweight dashboard for custom user-managed systemd services & Docker containers",
    version="1.2.0",
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app.include_router(services_router)
app.include_router(docker_router)


@app.get("/")
def index(request: Request):
    is_root = os.geteuid() == 0
    docker_only = is_docker_only()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "is_root": is_root,
            "docker_only": docker_only,
            "current_user": get_current_user(),
        },
    )


@app.get("/health")
def health():
    return {
        "status": "ok",
        "app": "service-viewer",
        "docker_only": is_docker_only(),
    }


@app.get("/metrics")
def root_metrics(allow_simulation: bool = Query(False)):
    """Standard Prometheus scrape endpoint (live-only by default)."""
    return prometheus_response(allow_simulation=allow_simulation)
