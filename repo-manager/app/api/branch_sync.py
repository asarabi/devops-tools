"""FastAPI routes for Branch Migration & Sync workflow."""

from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Query

from app.config import load_config
from app.repositories.history import default_history_repo
from app.schemas.branch_sync import DryRunRequest, ExecuteOptions, ExecuteRequest
from app.services.jenkins import (
    filter_executable_items,
    format_target_list,
    trigger_jenkins_build,
    validate_job_name,
)
from app.services.parser import parse_raw_text
from app.services.verifier import evaluate_batch

router = APIRouter(prefix="/api", tags=["branch-sync"])


@router.post("/dry-run")
async def dry_run_check(request: DryRunRequest):
    """Parse input lines and verify repository/branch existence via repo-scope or mock simulator."""
    cfg = load_config()
    repo_scope_url = cfg["repo_scope"]["url"].strip()

    items_to_check: List[Dict[str, Any]] = []
    if request.raw_text:
        items_to_check = parse_raw_text(request.raw_text)
    elif request.items:
        for idx, it in enumerate(request.items, start=1):
            items_to_check.append(
                {
                    "line_num": it.line_num or idx,
                    "from_repo": it.from_repo,
                    "from_branch": it.from_branch,
                    "to_repo": it.to_repo,
                    "to_branch": it.to_branch,
                    "status": "PENDING",
                }
            )

    if not items_to_check:
        raise HTTPException(status_code=400, detail="검증할 입력 데이터가 없습니다.")

    try:
        results = await evaluate_batch(items_to_check, repo_scope_url=repo_scope_url or None)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    ready_count = sum(1 for r in results if r.get("status") == "READY")
    warning_count = sum(1 for r in results if r.get("status") == "WARNING")
    error_count = len(results) - ready_count - warning_count

    return {
        "backend_mode": "repo-scope" if repo_scope_url else "mock-simulator",
        "repo_scope_url": repo_scope_url or None,
        "total": len(results),
        "summary": {
            "ready": ready_count,
            "warning": warning_count,
            "error": error_count,
        },
        "results": results,
    }


@router.post("/execute")
async def execute_in_jenkins(request: ExecuteRequest):
    """Trigger configured Jenkins job with verified items and persist execution history."""
    cfg = load_config()
    jenkins_cfg = cfg["jenkins"]
    opts = request.options or ExecuteOptions()

    jenkins_url = jenkins_cfg["url"]
    username = jenkins_cfg["username"]
    api_token = jenkins_cfg["api_token"]

    try:
        job_name = validate_job_name(jenkins_cfg["job_name"])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    item_dicts = [it.model_dump() for it in request.items]
    executable_items = filter_executable_items(
        item_dicts,
        skip_errors=opts.skip_errors,
        allow_overwrite=opts.allow_overwrite,
    )
    if not executable_items:
        raise HTTPException(status_code=400, detail="실행 가능한 유효한 항목이 없습니다.")

    execution_id = default_history_repo.generate_execution_id()
    timestamp = datetime.now(timezone.utc).isoformat()
    target_list = format_target_list(executable_items)
    sim_build_num = default_history_repo.next_simulated_build_number()

    try:
        trigger_res = await trigger_jenkins_build(
            jenkins_url=jenkins_url,
            job_name=job_name,
            username=username,
            api_token=api_token,
            execution_id=execution_id,
            target_list=target_list,
            simulated_build_number=sim_build_num,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    record = {
        "id": execution_id,
        "timestamp": timestamp,
        "input_text": request.raw_text or "",
        "job_name": job_name,
        "jenkins_url": jenkins_url,
        "build_url": trigger_res.build_url,
        "build_number": trigger_res.build_number,
        "total_items": len(item_dicts),
        "executed_items": len(executable_items),
        "skipped_items": len(item_dicts) - len(executable_items),
        "status": trigger_res.status,
        "note": trigger_res.note,
        "options": {
            "skip_errors": opts.skip_errors,
            "allow_overwrite": opts.allow_overwrite,
        },
        "dry_run_results": item_dicts,
        "executed_items_detail": executable_items,
    }
    default_history_repo.save(record)
    return record


@router.get("/history")
def get_execution_history(limit: int = Query(50, ge=1, le=200)):
    """Return recent execution summaries along with accurate total record count."""
    records = default_history_repo.list_summaries(limit=limit)
    return {
        "total": default_history_repo.count(),
        "returned": len(records),
        "history": records,
    }


@router.get("/history/{execution_id}")
def get_execution_detail(execution_id: str):
    """Return full detail of a specific execution, including input text for re-run."""
    try:
        record = default_history_repo.load(execution_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not record:
        raise HTTPException(status_code=404, detail=f"실행 기록 '{execution_id}'을(를) 찾을 수 없습니다.")
    return record


@router.delete("/history/{execution_id}")
def delete_execution(execution_id: str):
    """Delete a specific execution record."""
    try:
        deleted = default_history_repo.delete(execution_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not deleted:
        raise HTTPException(status_code=404, detail=f"실행 기록 '{execution_id}'을(를) 찾을 수 없습니다.")
    return {"deleted": execution_id}


@router.get("/jenkins/config")
def get_jenkins_config():
    """Return current Jenkins and repo-scope connectivity info (without exposing secrets)."""
    cfg = load_config()
    jenkins_cfg = cfg["jenkins"]
    repo_scope_cfg = cfg["repo_scope"]
    return {
        "jenkins": {
            "url": jenkins_cfg["url"],
            "job_name": jenkins_cfg["job_name"],
            "username": jenkins_cfg["username"],
            "has_token": bool(jenkins_cfg["api_token"]),
        },
        "repo_scope": {
            "url": repo_scope_cfg["url"],
            "configured": bool(repo_scope_cfg["url"]),
        },
    }
