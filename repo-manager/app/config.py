"""Centralized layered configuration loader (defaults -> YAML -> environment variables)."""

import logging
import os
from pathlib import Path
from typing import Any, Dict

import yaml

logger = logging.getLogger(__name__)

PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_DIR / "config.yaml"
DEFAULT_DATA_DIR = PROJECT_DIR / "data"

DEFAULT_JENKINS_URL = "http://localhost:9090"
DEFAULT_JENKINS_JOB = "repo-sync-pipeline"
DEFAULT_JENKINS_USER = "admin"
DEFAULT_SYNC_INTERVAL_MINUTES = 30


def get_config_path() -> Path:
    """Resolve config.yaml path dynamically from CONFIG_PATH env var or project root."""
    raw = os.environ.get("CONFIG_PATH")
    if raw:
        return Path(raw)
    return DEFAULT_CONFIG_PATH


def get_data_dir() -> Path:
    """Resolve persistent data directory relative to project root (or DATA_DIR env var)."""
    raw = os.environ.get("DATA_DIR")
    if raw:
        return Path(raw)
    return DEFAULT_DATA_DIR


def _default_config() -> Dict[str, Any]:
    return {
        "sync_interval_minutes": DEFAULT_SYNC_INTERVAL_MINUTES,
        "gerrit_instances": [],
        "github_instances": [],
        "jenkins": {
            "url": DEFAULT_JENKINS_URL,
            "job_name": DEFAULT_JENKINS_JOB,
            "username": DEFAULT_JENKINS_USER,
            "api_token": "",
        },
        "repo_scope": {
            "url": "",
        },
    }


def load_config(config_path: Path | str | None = None) -> Dict[str, Any]:
    """Load configuration with precedence: defaults < config.yaml < environment variables."""
    cfg = _default_config()
    path = Path(config_path) if config_path is not None else get_config_path()

    if path.exists() and path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
            if not isinstance(raw, dict):
                logger.warning("Ignoring non-mapping config file at %s", path)
                raw = {}
        except Exception as e:
            logger.warning("Failed to parse config file %s: %s", path, e)
            raw = {}

        if "sync_interval_minutes" in raw and raw["sync_interval_minutes"] is not None:
            try:
                cfg["sync_interval_minutes"] = max(1, int(raw["sync_interval_minutes"]))
            except (TypeError, ValueError):
                logger.warning("Invalid sync_interval_minutes in %s; using default", path)

        if isinstance(raw.get("gerrit_instances"), list):
            cfg["gerrit_instances"] = raw["gerrit_instances"]
        if isinstance(raw.get("github_instances"), list):
            cfg["github_instances"] = raw["github_instances"]

        if isinstance(raw.get("jenkins"), dict):
            for key in ("url", "job_name", "username", "api_token"):
                val = raw["jenkins"].get(key)
                if val is not None:
                    cfg["jenkins"][key] = str(val)

        if isinstance(raw.get("repo_scope"), dict):
            val = raw["repo_scope"].get("url")
            if val is not None:
                cfg["repo_scope"]["url"] = str(val)

    # Environment variables always take highest precedence
    env_overrides = {
        ("jenkins", "url"): os.environ.get("JENKINS_URL"),
        ("jenkins", "job_name"): os.environ.get("JENKINS_JOB"),
        ("jenkins", "username"): os.environ.get("JENKINS_USER"),
        ("jenkins", "api_token"): os.environ.get("JENKINS_TOKEN"),
        ("repo_scope", "url"): os.environ.get("REPO_SCOPE_URL"),
    }
    for (section, key), env_val in env_overrides.items():
        if env_val is not None:
            cfg[section][key] = env_val

    sync_env = os.environ.get("SYNC_INTERVAL_MINUTES")
    if sync_env is not None:
        try:
            cfg["sync_interval_minutes"] = max(1, int(sync_env))
        except ValueError:
            logger.warning("Invalid SYNC_INTERVAL_MINUTES=%r; ignoring", sync_env)

    return cfg
