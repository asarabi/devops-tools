"""Jenkins pipeline trigger client with SSRF and credential-exfiltration protections."""

from dataclasses import dataclass
import logging
import re
import urllib.parse
from typing import Any, Dict, List, Optional

try:
    import httpx
except ImportError:  # pragma: no cover
    httpx = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

JOB_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
JENKINS_TIMEOUT_SECONDS = 8.0


def validate_job_name(job_name: str) -> str:
    """Validate Jenkins job name to prevent URL path traversal."""
    clean = (job_name or "").strip()
    if not JOB_NAME_RE.match(clean) or ".." in clean:
        raise ValueError(f"유효하지 않은 Jenkins Job 이름입니다: {job_name!r}")
    return clean


def filter_executable_items(
    items: List[Dict[str, Any]],
    skip_errors: bool = True,
    allow_overwrite: bool = False,
) -> List[Dict[str, Any]]:
    """Filter dry-run verified items safely before dispatching to Jenkins."""
    executable: List[Dict[str, Any]] = []
    for it in items:
        status = (it.get("status") or "").upper()
        if status == "ERROR":
            if skip_errors:
                continue
            if it.get("action") in ("BLOCKED", "VERIFICATION_FAILED"):
                continue
            if not all(it.get(k) for k in ("from_repo", "from_branch", "to_repo", "to_branch")):
                continue
        if status == "WARNING" and not allow_overwrite:
            continue
        executable.append(it)
    return executable


def format_target_list(items: List[Dict[str, Any]]) -> str:
    return "\n".join(
        f"{it.get('from_repo', '')} {it.get('from_branch', '')} "
        f"{it.get('to_repo', '')} {it.get('to_branch', '')}"
        for it in items
    )


@dataclass
class JenkinsTriggerResult:
    status: str  # QUEUED | SIMULATED | FAILED
    build_url: str
    build_number: Any
    note: str


async def trigger_jenkins_build(
    jenkins_url: str,
    job_name: str,
    username: str,
    api_token: str,
    execution_id: str,
    target_list: str,
    simulated_build_number: int,
    http_client: Optional[Any] = None,
) -> JenkinsTriggerResult:
    """Trigger Jenkins buildWithParameters using server-configured credentials only."""
    base_url = (jenkins_url or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"유효하지 않은 Jenkins URL 설정입니다: {jenkins_url!r}")

    safe_job = validate_job_name(job_name)
    encoded_job = urllib.parse.quote(safe_job, safe="")
    trigger_url = f"{base_url}/job/{encoded_job}/buildWithParameters"
    sim_url = f"{base_url}/job/{encoded_job}/{simulated_build_number}/"

    if not api_token:
        return JenkinsTriggerResult(
            status="SIMULATED",
            build_url=sim_url,
            build_number=simulated_build_number,
            note="Jenkins API 토큰 미설정 (시뮬레이션 기록 저장)",
        )

    if http_client is None and httpx is None:
        return JenkinsTriggerResult(
            status="SIMULATED",
            build_url=sim_url,
            build_number=simulated_build_number,
            note="httpx 미설치로 시뮬레이션 기록 저장",
        )

    auth = (username, api_token) if username else None
    payload = {"TARGET_LIST": target_list, "EXECUTION_ID": execution_id}

    try:
        if http_client is not None:
            res = await http_client.post(trigger_url, auth=auth, data=payload)
        else:
            async with httpx.AsyncClient(timeout=JENKINS_TIMEOUT_SECONDS) as client:
                res = await client.post(trigger_url, auth=auth, data=payload)

        if res.status_code in (200, 201, 202):
            return JenkinsTriggerResult(
                status="QUEUED",
                build_url=f"{base_url}/job/{encoded_job}/lastBuild",
                build_number="queued",
                note="Jenkins Job 호출 완료",
            )

        logger.warning("Jenkins rejected trigger for %s with HTTP %s", safe_job, res.status_code)
        return JenkinsTriggerResult(
            status="FAILED",
            build_url=f"{base_url}/job/{encoded_job}/",
            build_number=None,
            note=f"Jenkins 호출 실패 (HTTP {res.status_code}) — 인증 정보 또는 CSRF Crumb/Job 권한을 확인하세요.",
        )
    except Exception as e:
        logger.info("Jenkins unreachable (%s); recording simulated execution.", type(e).__name__)
        return JenkinsTriggerResult(
            status="SIMULATED",
            build_url=sim_url,
            build_number=simulated_build_number,
            note="Jenkins 서버에 연결할 수 없어 시뮬레이션 기록으로 저장되었습니다.",
        )
