"""Repository metadata, inheritance tree, stats, and sync trigger routes."""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models import Branch, Permission, Repository, Source, get_db
from app.sync.scheduler import run_sync

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["repositories"])


def _serialize_permission(p: Permission) -> Dict[str, Any]:
    return {
        "ref_pattern": p.ref_pattern,
        "permission_name": p.permission_name,
        "group_name": p.group_name,
        "action": p.action,
    }


@router.get("/sources")
def list_sources(db: Session = Depends(get_db)):
    rows = (
        db.query(Source, func.count(Repository.id).label("repo_count"))
        .outerjoin(Repository, Repository.source_id == Source.id)
        .group_by(Source.id)
        .all()
    )
    return [
        {
            "id": s.id,
            "name": s.name,
            "source_type": s.source_type,
            "url": s.url,
            "last_synced": s.last_synced.isoformat() if s.last_synced else None,
            "repo_count": repo_count,
        }
        for s, repo_count in rows
    ]


@router.get("/repositories")
def list_repositories(
    source_id: Optional[int] = None,
    search: Optional[str] = None,
    state: Optional[str] = None,
    db: Session = Depends(get_db),
):
    query = db.query(Repository).options(
        joinedload(Repository.source),
        selectinload(Repository.branches),
        selectinload(Repository.permissions),
    )
    if source_id is not None:
        query = query.filter(Repository.source_id == source_id)
    if state:
        query = query.filter(Repository.state == state)
    if search:
        query = query.filter(Repository.name.ilike(f"%{search}%"))
    repos = query.order_by(Repository.name).all()

    return [
        {
            "id": r.id,
            "name": r.name,
            "description": r.description,
            "state": r.state,
            "source_name": r.source.name if r.source else "",
            "source_type": r.source.source_type if r.source else "",
            "parent_project": r.parent_project,
            "web_url": r.web_url,
            "default_branch": r.default_branch,
            "branch_count": len(r.branches),
            "has_local_permissions": len(r.permissions) > 0,
        }
        for r in repos
    ]


@router.get("/repositories/{repo_id}")
def get_repository(repo_id: int, db: Session = Depends(get_db)):
    repo = (
        db.query(Repository)
        .options(
            joinedload(Repository.source),
            selectinload(Repository.branches),
            selectinload(Repository.permissions),
        )
        .filter(Repository.id == repo_id)
        .first()
    )
    if not repo:
        raise HTTPException(status_code=404, detail=f"레포지토리(id={repo_id})를 찾을 수 없습니다.")

    # Build inheritance chain: self -> parent -> ... -> root (cycle-safe)
    inheritance_chain: List[Dict[str, Any]] = []
    visited = set()
    current: Optional[Repository] = repo
    while current:
        if current.name in visited:
            break
        visited.add(current.name)
        inheritance_chain.append(
            {
                "project": current.name,
                "is_self": current.id == repo.id,
                "permissions": [_serialize_permission(p) for p in current.permissions],
            }
        )
        if current.parent_project:
            current = (
                db.query(Repository)
                .options(selectinload(Repository.permissions))
                .filter_by(source_id=repo.source_id, name=current.parent_project)
                .first()
            )
        else:
            current = None

    return {
        "id": repo.id,
        "name": repo.name,
        "description": repo.description,
        "state": repo.state,
        "source_name": repo.source.name if repo.source else "",
        "source_type": repo.source.source_type if repo.source else "",
        "parent_project": repo.parent_project,
        "web_url": repo.web_url,
        "default_branch": repo.default_branch,
        "has_local_permissions": len(repo.permissions) > 0,
        "branches": [{"name": b.name, "revision": b.revision} for b in repo.branches],
        "permissions": [_serialize_permission(p) for p in repo.permissions],
        "inheritance_chain": inheritance_chain,
    }


@router.get("/inheritance")
def get_inheritance_tree(source_id: Optional[int] = None, db: Session = Depends(get_db)):
    """Build Gerrit project inheritance tree."""
    query = db.query(Repository).join(Source).filter(Source.source_type == "gerrit")
    if source_id is not None:
        query = query.filter(Repository.source_id == source_id)
    repos = query.order_by(Repository.name).all()

    tree: Dict[str, List[Dict[str, Any]]] = {}
    for r in repos:
        parent = r.parent_project or "(root)"
        tree.setdefault(parent, []).append({"id": r.id, "name": r.name, "state": r.state})
    return tree


@router.get("/stats")
def get_stats(db: Session = Depends(get_db)):
    total_repos = db.query(func.count(Repository.id)).scalar() or 0
    total_branches = db.query(func.count(Branch.id)).scalar() or 0
    total_sources = db.query(func.count(Source.id)).scalar() or 0
    gerrit_repos = (
        db.query(func.count(Repository.id)).join(Source).filter(Source.source_type == "gerrit").scalar() or 0
    )
    github_repos = (
        db.query(func.count(Repository.id)).join(Source).filter(Source.source_type == "github").scalar() or 0
    )

    repo_counts = dict(
        db.query(Repository.source_id, func.count(Repository.id)).group_by(Repository.source_id).all()
    )
    branch_counts = dict(
        db.query(Repository.source_id, func.count(Branch.id))
        .join(Branch, Branch.repository_id == Repository.id)
        .group_by(Repository.source_id)
        .all()
    )

    sources = db.query(Source).all()
    per_source = [
        {
            "name": s.name,
            "source_type": s.source_type,
            "repo_count": repo_counts.get(s.id, 0),
            "branch_count": branch_counts.get(s.id, 0),
            "last_synced": s.last_synced.isoformat() if s.last_synced else None,
        }
        for s in sources
    ]

    return {
        "total_sources": total_sources,
        "total_repos": total_repos,
        "total_branches": total_branches,
        "gerrit_repos": gerrit_repos,
        "github_repos": github_repos,
        "per_source": per_source,
    }


@router.post("/sync")
def trigger_sync():
    summary = run_sync()
    if summary.get("skipped"):
        raise HTTPException(status_code=409, detail="이미 동기화 작업이 실행 중입니다.")
    if summary.get("errors"):
        return {
            "status": "partial_error" if summary.get("synced") else "error",
            "synced": summary.get("synced", []),
            "error_count": len(summary["errors"]),
        }
    return {"status": "ok", "synced": summary.get("synced", [])}
