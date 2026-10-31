from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import PlainTextResponse
from typing import Optional
from ..core import docker_manager

router = APIRouter(prefix="/api/docker", tags=["docker"])


@router.get("/status")
def get_docker_status():
    """Check Docker daemon accessibility and version info."""
    available, message, ver = docker_manager.is_docker_available()
    return {
        "available": available,
        "message": message,
        "version": ver,
    }


@router.get("/containers")
def list_containers(allow_simulation: bool = Query(True)):
    """Retrieve all Docker containers, real-time metrics, and KPI summary."""
    containers, kpis, is_live, message = docker_manager.get_all_containers(allow_simulation=allow_simulation)
    return {
        "stats": kpis,
        "containers": containers,
        "is_live": is_live,
        "message": message,
    }


@router.get("/containers/{container_id}")
def inspect_container(container_id: str):
    """Inspect detailed configuration and metadata for a container."""
    data = docker_manager.get_container_inspect(container_id)
    if "error" in data:
        raise HTTPException(status_code=400, detail=data["error"])
    return {"id": container_id, "inspect": data}


@router.post("/containers/{container_id}/{action}")
def control_container(container_id: str, action: str):
    """Control a container: start, stop, restart, pause, unpause."""
    action = action.lower()
    ok, msg = docker_manager.control_container(container_id, action)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": True, "message": msg}


@router.get("/containers/{container_id}/logs")
def get_container_logs(container_id: str, lines: int = Query(100, ge=1, le=2000)):
    """Fetch stdout/stderr logs from a container."""
    logs = docker_manager.get_container_logs(container_id, lines=lines)
    return {
        "id": container_id,
        "lines": lines,
        "logs": logs,
    }


@router.get("/metrics", response_class=PlainTextResponse)
def get_metrics():
    """Prometheus exposition metrics endpoint for Docker containers."""
    metrics_text = docker_manager.generate_prometheus_metrics()
    return Response(content=metrics_text, media_type="text/plain; version=0.0.4; charset=utf-8")

