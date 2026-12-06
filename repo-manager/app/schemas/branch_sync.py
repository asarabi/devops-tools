"""Pydantic request/response schemas for Branch Sync API."""

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class SyncItemInput(BaseModel):
    from_repo: str
    from_branch: str
    to_repo: str
    to_branch: str
    line_num: Optional[int] = None


class VerifiedSyncItem(BaseModel):
    """Typed item sent from dry-run verification to execute endpoint."""

    model_config = ConfigDict(extra="allow")

    from_repo: str = ""
    from_branch: str = ""
    to_repo: str = ""
    to_branch: str = ""
    line_num: Optional[int] = None
    status: str = "PENDING"
    action: Optional[str] = None
    message: Optional[str] = None


class DryRunRequest(BaseModel):
    raw_text: Optional[str] = None
    items: Optional[List[SyncItemInput]] = None


class ExecuteOptions(BaseModel):
    """Execution safety flags.

    Note: Jenkins URL, job name, and credentials are intentionally configured
    on the server (`config.yaml` / env vars) and are not accepted from clients
    to prevent SSRF and credential exfiltration.
    """

    skip_errors: bool = True
    allow_overwrite: bool = False


class ExecuteRequest(BaseModel):
    raw_text: Optional[str] = None
    items: List[VerifiedSyncItem] = Field(default_factory=list)
    options: Optional[ExecuteOptions] = None
