"""GitHub repository and branch sync client (httpx-based with pagination & deduplication)."""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy.orm import Session

from app.models import Branch, Repository, Source

logger = logging.getLogger(__name__)
HTTP_TIMEOUT_SECONDS = 30.0


class GitHubSync:
    def __init__(self, url: str, token: str, timeout: float = HTTP_TIMEOUT_SECONDS):
        self.url = url.rstrip("/")
        self.client = httpx.Client(
            headers={
                "Authorization": f"token {token}",
                "Accept": "application/vnd.github.v3+json",
            },
            timeout=timeout,
        )

    def __enter__(self) -> "GitHubSync":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self.client.close()

    def _paginate(self, path: str, extra_params: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        page = 1
        while True:
            params: Dict[str, Any] = {"per_page": 100, "page": page}
            if extra_params:
                params.update(extra_params)
            resp = self.client.get(f"{self.url}{path}", params=params)
            resp.raise_for_status()
            data = resp.json()
            if not data:
                break
            items.extend(data)
            if len(data) < 100:
                break
            page += 1
        return items

    def get_org_repos(self, org: str) -> List[Dict[str, Any]]:
        return self._paginate(f"/orgs/{org}/repos")

    def get_user_repos(self) -> List[Dict[str, Any]]:
        return self._paginate("/user/repos", extra_params={"affiliation": "owner"})

    def get_branches(self, owner: str, repo_name: str) -> List[Dict[str, Any]]:
        return self._paginate(f"/repos/{owner}/{repo_name}/branches")


def sync_github(db: Session, instance_config: Dict[str, Any]) -> int:
    name = instance_config["name"]
    url = instance_config.get("url", "https://api.github.com").rstrip("/")
    token = instance_config["token"]
    orgs = instance_config.get("orgs") or []
    include_user_repos = bool(instance_config.get("include_user_repos", False))

    logger.info("Syncing GitHub instance: %s", name)

    # Fetch all remote data BEFORE deleting existing rows
    repos_by_name: Dict[str, Dict[str, Any]] = {}
    branches_by_repo: Dict[str, List[Dict[str, Any]]] = {}

    with GitHubSync(url, token) as client:
        for org in orgs:
            try:
                for r in client.get_org_repos(org):
                    full_name = r.get("full_name") or r.get("name", "")
                    if full_name:
                        repos_by_name[full_name] = r
            except Exception as e:
                logger.error("Failed to fetch repos for org %s: %s", org, e)

        if include_user_repos:
            try:
                for r in client.get_user_repos():
                    full_name = r.get("full_name") or r.get("name", "")
                    if full_name:
                        repos_by_name[full_name] = r
            except Exception as e:
                logger.error("Failed to fetch user repos: %s", e)

        for full_name in repos_by_name:
            try:
                owner, repo_name = full_name.split("/", 1) if "/" in full_name else ("", full_name)
                branches_by_repo[full_name] = client.get_branches(owner, repo_name)
            except Exception as e:
                logger.warning("Failed to get branches for %s: %s", full_name, e)
                branches_by_repo[full_name] = []

    source = db.query(Source).filter_by(name=name).first()
    if not source:
        source = Source(name=name, source_type="github", url=url)
        db.add(source)
        db.flush()
    else:
        source.url = url

    for existing_repo in list(source.repositories):
        db.delete(existing_repo)
    db.flush()

    for full_name, r in repos_by_name.items():
        repo = Repository(
            source_id=source.id,
            name=full_name,
            description=r.get("description") or "",
            state="ARCHIVED" if r.get("archived") else "ACTIVE",
            web_url=r.get("html_url", ""),
            default_branch=r.get("default_branch") or "main",
        )
        db.add(repo)
        db.flush()

        for b in branches_by_repo.get(full_name, []):
            db.add(
                Branch(
                    repository_id=repo.id,
                    name=b.get("name", ""),
                    revision=((b.get("commit") or {}).get("sha") or "")[:12],
                )
            )

    source.last_synced = datetime.now(timezone.utc)
    db.commit()
    logger.info("GitHub sync complete: %s (%d repos)", name, len(repos_by_name))
    return len(repos_by_name)
