"""Gerrit repository, branch, and ACL sync client (HTTP REST & SSH)."""

from datetime import datetime, timezone
import json
import logging
import os
import shlex
import urllib.parse
from typing import Any, Dict, List

import httpx
import paramiko
from sqlalchemy.orm import Session

from app.models import Branch, Permission, Repository, Source

logger = logging.getLogger(__name__)
HTTP_TIMEOUT_SECONDS = 30.0
SSH_TIMEOUT_SECONDS = 20.0


def strip_gerrit_prefix(text: str) -> str:
    """Strip Gerrit's XSSI protection prefix `)]}'` from JSON responses."""
    if text.startswith(")]}'"):
        text = text[4:]
    return text.strip()


class GerritSyncHTTP:
    def __init__(self, url: str, username: str, password: str, timeout: float = HTTP_TIMEOUT_SECONDS):
        self.url = url.rstrip("/")
        self.client = httpx.Client(auth=(username, password), timeout=timeout)

    def __enter__(self) -> "GerritSyncHTTP":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self.client.close()

    def get_projects(self) -> Dict[str, Any]:
        projects: Dict[str, Any] = {}
        start = 0
        while True:
            resp = self.client.get(f"{self.url}/a/projects/", params={"d": "", "S": start, "n": 500})
            resp.raise_for_status()
            data = json.loads(strip_gerrit_prefix(resp.text))
            if not data:
                break
            projects.update(data)
            if len(data) < 500:
                break
            start += 500
        return projects

    def get_branches(self, project_name: str) -> List[Dict[str, Any]]:
        encoded = urllib.parse.quote(project_name, safe="")
        resp = self.client.get(f"{self.url}/a/projects/{encoded}/branches/")
        resp.raise_for_status()
        data = json.loads(strip_gerrit_prefix(resp.text))
        return data if isinstance(data, list) else []

    def get_access(self, project_name: str) -> Dict[str, Any]:
        encoded = urllib.parse.quote(project_name, safe="")
        resp = self.client.get(f"{self.url}/a/projects/{encoded}/access")
        resp.raise_for_status()
        data = json.loads(strip_gerrit_prefix(resp.text))
        return data if isinstance(data, dict) else {}


class GerritSyncSSH:
    """Gerrit SSH sync client with proper hostname parsing, quoting, host-key checks, and connection reuse."""

    def __init__(
        self,
        url: str,
        username: str,
        ssh_key: str,
        ssh_port: int = 29418,
        strict_host_key_checking: bool = True,
    ):
        parsed = urllib.parse.urlparse(url if "://" in url else f"ssh://{url}")
        self.hostname = parsed.hostname or url.split("/")[0]
        self.username = username
        self.ssh_key = os.path.expanduser(ssh_key) if ssh_key else None
        self.ssh_port = int(ssh_port)
        self.strict_host_key_checking = strict_host_key_checking
        self._client: paramiko.SSHClient | None = None

    def __enter__(self) -> "GerritSyncSSH":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _get_client(self) -> paramiko.SSHClient:
        if self._client is None:
            client = paramiko.SSHClient()
            client.load_system_host_keys()
            if self.strict_host_key_checking:
                client.set_missing_host_key_policy(paramiko.RejectPolicy())
            else:
                logger.warning("SSH strict_host_key_checking disabled for %s", self.hostname)
                client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(
                self.hostname,
                port=self.ssh_port,
                username=self.username,
                key_filename=self.ssh_key,
                timeout=SSH_TIMEOUT_SECONDS,
                banner_timeout=SSH_TIMEOUT_SECONDS,
                auth_timeout=SSH_TIMEOUT_SECONDS,
            )
            self._client = client
        return self._client

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def _exec_ssh(self, command: str) -> str:
        client = self._get_client()
        _, stdout, stderr = client.exec_command(f"gerrit {command}", timeout=SSH_TIMEOUT_SECONDS)
        output = stdout.read().decode("utf-8", errors="replace")
        error = stderr.read().decode("utf-8", errors="replace")
        if error and "fatal" in error.lower():
            logger.error("Gerrit SSH error: %s", error.strip())
        return output

    def get_projects(self) -> Dict[str, Any]:
        output = self._exec_ssh("ls-projects --format json --description")
        return json.loads(output) if output.strip() else {}

    def get_branches(self, project_name: str) -> List[Dict[str, Any]]:
        """Query project HEAD/branch metadata safely via quoted `ls-projects`."""
        quoted = shlex.quote(project_name)
        output = self._exec_ssh(f"ls-projects --format json -b HEAD -m {quoted}")
        if not output.strip():
            return []
        parsed = json.loads(output)
        if not isinstance(parsed, dict):
            return []
        info = parsed.get(project_name)
        if not isinstance(info, dict):
            return []
        branches_map = info.get("branches") or {}
        return [
            {"ref": ref_name, "revision": rev or ""}
            for ref_name, rev in branches_map.items()
        ]

    def get_access(self, project_name: str) -> Dict[str, Any]:
        # Gerrit SSH CLI has no equivalent to REST /access endpoint.
        return {}


def _upsert_source(db: Session, name: str, source_type: str, url: str) -> Source:
    source = db.query(Source).filter_by(name=name).first()
    if not source:
        source = Source(name=name, source_type=source_type, url=url)
        db.add(source)
        db.flush()
    else:
        source.url = url
    return source


def sync_gerrit(db: Session, instance_config: Dict[str, Any]) -> int:
    name = instance_config["name"]
    url = instance_config["url"].rstrip("/")
    auth_type = instance_config.get("auth_type", "http")

    logger.info("Syncing Gerrit instance: %s (%s)", name, auth_type)

    if auth_type == "ssh":
        client_ctx: Any = GerritSyncSSH(
            url=url,
            username=instance_config["username"],
            ssh_key=instance_config.get("ssh_key", ""),
            ssh_port=instance_config.get("ssh_port", 29418),
            strict_host_key_checking=instance_config.get("strict_host_key_checking", True),
        )
    else:
        client_ctx = GerritSyncHTTP(
            url=url,
            username=instance_config["username"],
            password=instance_config["password"],
        )

    # Fetch remote data before modifying DB rows to avoid data loss on remote failure
    with client_ctx as client:
        projects = client.get_projects()
        fetched_entries = []
        for project_name, project_info in projects.items():
            branches: List[Dict[str, Any]] = []
            access: Dict[str, Any] = {}
            try:
                branches = client.get_branches(project_name)
            except Exception as e:
                logger.warning("Failed to get branches for %s: %s", project_name, e)
            try:
                access = client.get_access(project_name)
            except Exception as e:
                logger.warning("Failed to get access for %s: %s", project_name, e)
            fetched_entries.append((project_name, project_info, branches, access))

    source = _upsert_source(db, name=name, source_type="gerrit", url=url)

    # ORM-level cascade cleanup (plus SQLite ON DELETE CASCADE)
    for existing_repo in list(source.repositories):
        db.delete(existing_repo)
    db.flush()

    for project_name, project_info, branches, access in fetched_entries:
        info = project_info if isinstance(project_info, dict) else {}
        encoded_proj = urllib.parse.quote(project_name, safe="")
        repo = Repository(
            source_id=source.id,
            name=project_name,
            description=info.get("description") or "",
            state=info.get("state", "ACTIVE"),
            web_url=f"{url}/admin/repos/{encoded_proj}",
        )
        db.add(repo)
        db.flush()

        for b in branches:
            ref = b.get("ref", "")
            db.add(
                Branch(
                    repository_id=repo.id,
                    name=ref.replace("refs/heads/", ""),
                    revision=(b.get("revision") or "")[:12],
                )
            )

        if access:
            inherits_from = access.get("inherits_from") or {}
            if inherits_from:
                repo.parent_project = inherits_from.get("name", "")
            groups_map = access.get("groups") or {}
            for ref_pattern, ref_info in (access.get("local") or {}).items():
                for perm_name, perm_info in (ref_info.get("permissions") or {}).items():
                    for group_id, rule_info in (perm_info.get("rules") or {}).items():
                        resolved_group = (groups_map.get(group_id) or {}).get("name") or group_id
                        db.add(
                            Permission(
                                repository_id=repo.id,
                                ref_pattern=ref_pattern,
                                permission_name=perm_name,
                                group_name=resolved_group,
                                action=rule_info.get("action", "ALLOW"),
                            )
                        )

    source.last_synced = datetime.now(timezone.utc)
    db.commit()
    logger.info("Gerrit sync complete: %s (%d projects)", name, len(fetched_entries))
    return len(fetched_entries)
