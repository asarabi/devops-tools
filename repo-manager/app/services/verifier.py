"""Dry-run branch verification via repo-scope backend or built-in mock simulator."""

import asyncio
import logging
from typing import Any, Dict, List, Optional

try:
    import httpx
except ImportError:  # pragma: no cover - allows pure unit testing without httpx
    httpx = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

REPO_SCOPE_TIMEOUT_SECONDS = 4.0
MAX_CONCURRENT_CHECKS = 10


def _syntax_error_result(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        **item,
        "status": "ERROR",
        "action": "BLOCKED",
        "source_exists": False,
        "source_branch_exists": False,
        "target_exists": False,
        "target_branch_exists": False,
        "message": item.get("error", "구문 오류"),
    }


def evaluate_mock(item: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic local simulator used when repo-scope backend is not configured."""
    if item.get("status") == "ERROR":
        return _syntax_error_result(item)

    from_repo = item.get("from_repo", "").lower()
    from_branch = item.get("from_branch", "").lower()
    to_branch = item.get("to_branch", "").lower()

    if "notfound" in from_repo or "missing" in from_repo or from_repo.startswith("invalid/"):
        return {
            **item,
            "status": "ERROR",
            "action": "BLOCKED",
            "source_exists": False,
            "source_branch_exists": False,
            "target_exists": True,
            "target_branch_exists": False,
            "message": f"소스 레포 '{item['from_repo']}'를 찾을 수 없습니다.",
        }

    if from_branch in ("missing", "404", "none"):
        return {
            **item,
            "status": "ERROR",
            "action": "BLOCKED",
            "source_exists": True,
            "source_branch_exists": False,
            "target_exists": True,
            "target_branch_exists": False,
            "message": f"소스 브랜치 '{item['from_branch']}'가 존재하지 않습니다.",
        }

    if to_branch in ("main", "master", "release", "production") or "overwrite" in to_branch:
        return {
            **item,
            "status": "WARNING",
            "action": "OVERWRITE",
            "source_exists": True,
            "source_branch_exists": True,
            "target_exists": True,
            "target_branch_exists": True,
            "message": f"타겟 브랜치 '{item['to_branch']}'가 이미 존재합니다 (덮어쓰기 주의 필요).",
        }

    return {
        **item,
        "status": "READY",
        "action": "CREATE_BRANCH",
        "source_exists": True,
        "source_branch_exists": True,
        "target_exists": True,
        "target_branch_exists": False,
        "message": f"소스 검증 완료. 타겟 브랜치 '{item['to_branch']}'가 신규 생성됩니다.",
    }


async def _verify_one_remote(
    client: Any,
    semaphore: asyncio.Semaphore,
    item: Dict[str, Any],
    endpoint: str,
) -> Dict[str, Any]:
    if item.get("status") == "ERROR":
        return _syntax_error_result(item)

    async with semaphore:
        try:
            resp = await client.post(
                endpoint,
                json={
                    "from_repo": item["from_repo"],
                    "from_branch": item["from_branch"],
                    "to_repo": item["to_repo"],
                    "to_branch": item["to_branch"],
                },
            )
            if resp.status_code == 200:
                data = resp.json()
                return {**item, **data}
            logger.warning("repo-scope returned HTTP %s for %s", resp.status_code, item["from_repo"])
            return {
                **item,
                "status": "ERROR",
                "action": "VERIFICATION_FAILED",
                "source_exists": False,
                "source_branch_exists": False,
                "target_exists": False,
                "target_branch_exists": False,
                "message": f"repo-scope 검증 서버 오류 (HTTP {resp.status_code})",
            }
        except Exception as e:
            logger.warning("Failed to contact repo-scope at %s: %s", endpoint, e)
            return {
                **item,
                "status": "ERROR",
                "action": "VERIFICATION_FAILED",
                "source_exists": False,
                "source_branch_exists": False,
                "target_exists": False,
                "target_branch_exists": False,
                "message": "repo-scope 검증 서버에 연결할 수 없습니다 (실행 안전을 위해 차단됨).",
            }


async def evaluate_batch(
    items: List[Dict[str, Any]],
    repo_scope_url: Optional[str] = None,
    http_client: Any = None,
) -> List[Dict[str, Any]]:
    """Verify all parsed items using repo-scope (concurrently) or local mock simulator.

    When repo_scope_url is configured, failures are reported explicitly as ERROR
    instead of silently falling back to mock evaluation.
    """
    clean_url = (repo_scope_url or "").strip().rstrip("/")
    if not clean_url:
        return [evaluate_mock(it) for it in items]

    endpoint = f"{clean_url}/api/verify"
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_CHECKS)

    if http_client is not None:
        return list(
            await asyncio.gather(
                *(_verify_one_remote(http_client, semaphore, it, endpoint) for it in items)
            )
        )

    if httpx is None:
        raise RuntimeError("httpx 패키지가 설치되어 있지 않아 repo-scope 연동이 불가능합니다.")

    async with httpx.AsyncClient(timeout=REPO_SCOPE_TIMEOUT_SECONDS) as client:
        return list(
            await asyncio.gather(
                *(_verify_one_remote(client, semaphore, it, endpoint) for it in items)
            )
        )
