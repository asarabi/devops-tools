"""Background sync scheduler with mutex locking and per-instance rollback isolation."""

import logging
import threading
from typing import Any, Dict, List

from apscheduler.schedulers.background import BackgroundScheduler

from app.config import load_config
from app.models import SessionLocal
from app.sync.gerrit import sync_gerrit
from app.sync.github import sync_github

logger = logging.getLogger(__name__)
scheduler = BackgroundScheduler()
_sync_lock = threading.Lock()


def run_sync() -> Dict[str, Any]:
    """Run Gerrit and GitHub sync across configured instances (non-overlapping)."""
    if not _sync_lock.acquire(blocking=False):
        logger.info("Sync already in progress; skipping concurrent trigger.")
        return {"skipped": True, "synced": [], "errors": []}

    synced: List[str] = []
    errors: List[Dict[str, str]] = []
    try:
        config = load_config()
        db = SessionLocal()
        try:
            for instance in config.get("gerrit_instances") or []:
                inst_name = instance.get("name", "unknown")
                try:
                    sync_gerrit(db, instance)
                    synced.append(f"gerrit:{inst_name}")
                except Exception as e:
                    db.rollback()
                    logger.error("Gerrit sync failed for %s: %s", inst_name, e)
                    errors.append({"instance": inst_name, "type": "gerrit", "error": type(e).__name__})

            for instance in config.get("github_instances") or []:
                inst_name = instance.get("name", "unknown")
                try:
                    sync_github(db, instance)
                    synced.append(f"github:{inst_name}")
                except Exception as e:
                    db.rollback()
                    logger.error("GitHub sync failed for %s: %s", inst_name, e)
                    errors.append({"instance": inst_name, "type": "github", "error": type(e).__name__})
        finally:
            db.close()
    finally:
        _sync_lock.release()

    return {"skipped": False, "synced": synced, "errors": errors}


def start_scheduler() -> None:
    config = load_config()
    interval = int(config.get("sync_interval_minutes", 30))
    scheduler.add_job(
        run_sync,
        "interval",
        minutes=interval,
        id="sync_all",
        replace_existing=True,
        max_instances=1,
    )
    if not scheduler.running:
        scheduler.start()
    logger.info("Scheduler started (interval: %dm)", interval)


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Scheduler shut down cleanly")
