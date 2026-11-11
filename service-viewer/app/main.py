import os
from pathlib import Path
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from .api.services import router as services_router
from .api.docker import router as docker_router
from .core import docker_manager

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(
    title="Service Viewer",
    description="Dedicated lightweight dashboard for custom user-managed systemd services & Docker containers",
    version="1.1.0",
)

# Static & Templates
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

# API Routes
app.include_router(services_router)
app.include_router(docker_router)


@app.get("/")
def index(request: Request):
    is_root = os.geteuid() == 0
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"is_root": is_root},
    )


@app.get("/health")
def health():
    return {"status": "ok", "app": "service-viewer"}


@app.get("/metrics")
def root_metrics():
    """Standard Prometheus scrape endpoint."""
    metrics_text = docker_manager.generate_prometheus_metrics()
    return Response(content=metrics_text, media_type="text/plain; version=0.0.4; charset=utf-8")
