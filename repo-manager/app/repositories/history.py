"""Safe, atomic JSON file repository for branch sync execution history."""

import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import get_data_dir

logger = logging.getLogger(__name__)

EXECUTION_ID_RE = re.compile(r"^exec-\d+(?:-[a-f0-9]{4,16})?$")


def validate_execution_id(execution_id: str) -> str:
    """Validate execution ID format to block path traversal attacks."""
    eid = (execution_id or "").strip()
    if not EXECUTION_ID_RE.match(eid):
        raise ValueError(f"유효하지 않은 실행 ID 형식입니다: {execution_id!r}")
    return eid


class HistoryRepository:
    """Persistent JSON history store with atomic writes and strict path containment."""

    def __init__(self, history_dir: Optional[Path] = None):
        self._history_dir = history_dir
        self._lock = threading.Lock()

    @property
    def history_dir(self) -> Path:
        base = self._history_dir if self._history_dir is not None else (get_data_dir() / "history")
        base.mkdir(parents=True, exist_ok=True)
        return base

    @staticmethod
    def generate_execution_id() -> str:
        """Generate a collision-resistant, lexicographically sortable execution ID."""
        ms = int(time.time() * 1000)
        suffix = secrets.token_hex(3)
        return f"exec-{ms}-{suffix}"

    def _safe_path(self, execution_id: str) -> Path:
        valid_id = validate_execution_id(execution_id)
        root = self.history_dir.resolve()
        candidate = (root / f"{valid_id}.json").resolve()
        if not candidate.is_relative_to(root):
            raise ValueError(f"허용되지 않은 경로 접근입니다: {execution_id!r}")
        return candidate

    def save(self, record: Dict[str, Any]) -> Path:
        filepath = self._safe_path(record["id"])
        with self._lock:
            fd, tmp_name = tempfile.mkstemp(prefix=".exec-", suffix=".tmp", dir=str(filepath.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(record, f, ensure_ascii=False, indent=2)
                os.replace(tmp_name, filepath)
            except Exception:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
                raise
        logger.info("Execution record saved: %s", filepath)
        return filepath

    def load(self, execution_id: str) -> Optional[Dict[str, Any]]:
        filepath = self._safe_path(execution_id)
        if not filepath.exists():
            return None
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)

    def delete(self, execution_id: str) -> bool:
        filepath = self._safe_path(execution_id)
        with self._lock:
            if not filepath.exists():
                return False
            filepath.unlink()
            return True

    def count(self) -> int:
        return sum(1 for _ in self.history_dir.glob("exec-*.json"))

    def next_simulated_build_number(self) -> int:
        """Compute a monotonic simulated build number without reusing deleted numbers."""
        max_num = 100
        for fp in self.history_dir.glob("exec-*.json"):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    bn = json.load(f).get("build_number")
                if isinstance(bn, int) and bn > max_num:
                    max_num = bn
            except Exception:
                continue
        return max_num + 1

    def list_summaries(self, limit: int = 50) -> List[Dict[str, Any]]:
        files = sorted(self.history_dir.glob("exec-*.json"), reverse=True)
        records: List[Dict[str, Any]] = []
        for fp in files[:limit]:
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    rec = json.load(f)
                records.append(
                    {
                        "id": rec.get("id"),
                        "timestamp": rec.get("timestamp"),
                        "job_name": rec.get("job_name"),
                        "build_url": rec.get("build_url"),
                        "build_number": rec.get("build_number"),
                        "total_items": rec.get("total_items"),
                        "executed_items": rec.get("executed_items"),
                        "skipped_items": rec.get("skipped_items"),
                        "status": rec.get("status"),
                        "note": rec.get("note"),
                    }
                )
            except Exception as e:
                logger.warning("Failed to read history file %s: %s", fp, e)
        return records


default_history_repo = HistoryRepository()
