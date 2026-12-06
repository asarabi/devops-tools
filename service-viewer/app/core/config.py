"""Centralized runtime configuration for Service Viewer."""

import getpass
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BASE_DIR.parent
DATA_DIR = Path(os.environ.get("SERVICE_VIEWER_DATA_DIR", str(PROJECT_DIR / "data")))

DOCKER_SOCKET_DEFAULT = "/var/run/docker.sock"
SELF_SERVICE_NAMES = frozenset({"service-viewer.service", "service-viewer"})
SELF_CONTAINER_NAMES = frozenset({"service-viewer"})


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def is_docker_only() -> bool:
    """Return True when explicitly configured or running inside a container."""
    if os.environ.get("DOCKER_ONLY") is not None:
        return env_bool("DOCKER_ONLY", default=False)
    return Path("/.dockerenv").exists()


def get_host() -> str:
    return os.environ.get("HOST", "0.0.0.0")


def get_port() -> int:
    try:
        return int(os.environ.get("PORT", "8082"))
    except ValueError:
        return 8082


def is_reload_enabled() -> bool:
    return env_bool("RELOAD", default=False)


def get_current_user() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return os.environ.get("USER", "user")


def get_docker_socket() -> str:
    return os.environ.get("DOCKER_SOCKET", DOCKER_SOCKET_DEFAULT)


def get_docker_host() -> str | None:
    return os.environ.get("DOCKER_HOST") or None
