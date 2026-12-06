"""High-level Docker container monitoring, control, inspect, and metrics orchestration."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
import socket
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from ..config import SELF_CONTAINER_NAMES, get_current_user
from .client import DockerClient, validate_container_id
from .metrics import (
    decode_docker_stream,
    empty_kpis,
    empty_metrics,
    parse_container_stats,
    parse_ports,
    summarize_kpis,
)
from .prometheus import format_prometheus_metrics
from .simulation import (
    control_mock_container,
    get_mock_containers,
    get_mock_inspect,
    get_mock_logs,
)

docker_client = DockerClient()

SENSITIVE_ENV_KEYWORDS = ("SECRET", "PASSWORD", "PASSWD", "TOKEN", "API_KEY", "PRIVATE_KEY", "CREDENTIAL", "AUTH")
VALID_ACTIONS = frozenset({"start", "stop", "restart", "pause", "unpause"})


def _get_client(client: Optional[DockerClient] = None) -> DockerClient:
    return client or docker_client


def mask_sensitive_envs(env_list: List[str]) -> List[str]:
    """Mask values of likely secret environment variables in Inspect output."""
    masked: List[str] = []
    for entry in env_list or []:
        if "=" not in entry:
            masked.append(entry)
            continue
        key, val = entry.split("=", 1)
        upper_key = key.upper()
        if val and any(kw in upper_key for kw in SENSITIVE_ENV_KEYWORDS):
            masked.append(f"{key}=•••••••• (masked)")
        else:
            masked.append(entry)
    return masked


def is_self_container(container_id: str, container_name: str = "") -> bool:
    """Return True if the target container appears to be this Service Viewer instance."""
    clean_name = (container_name or "").lstrip("/").lower()
    if clean_name in SELF_CONTAINER_NAMES:
        return True
    try:
        hostname = socket.gethostname().strip()
        if hostname and container_id and (
            container_id.startswith(hostname) or hostname.startswith(container_id[:12])
        ):
            if os.path.exists("/.dockerenv"):
                return True
    except Exception:
        pass
    return False


def is_docker_available(client: Optional[DockerClient] = None) -> Tuple[bool, str, Dict[str, Any]]:
    """Check whether Docker daemon is reachable and return version metadata."""
    cli = _get_client(client)
    if not cli.host and not os.path.exists(cli.socket_path):
        return (
            False,
            f"도커 소켓 파일({cli.socket_path})이 존재하지 않습니다. 도커 데몬이 실행 중인지 확인하세요.",
            {},
        )

    try:
        if cli.ping(raise_on_error=True):
            return True, "도커 데몬에 성공적으로 연결되었습니다.", cli.get_version()
        return False, "도커 데몬 응답이 올바르지 않습니다 (ping 실패).", {}
    except PermissionError:
        user = get_current_user()
        return (
            False,
            f"도커 소켓 접근 권한이 없습니다. 관리자 권한으로 실행하거나 'sudo usermod -aG docker {user}' 설정을 확인하세요.",
            {},
        )
    except Exception as e:
        return False, f"도커 데몬 연결 실패: {e}", {}


def _fetch_single_container_stats(cli: DockerClient, cid: str) -> Dict[str, Any]:
    try:
        safe_cid = urllib.parse.quote(cid, safe="")
        status, data = cli.request("GET", f"/containers/{safe_cid}/stats?stream=false", timeout=3.0)
        if status == 200:
            return parse_container_stats(json.loads(data.decode("utf-8")))
    except Exception:
        pass
    return empty_metrics()


def get_all_containers(
    allow_simulation: bool = True,
    client: Optional[DockerClient] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], bool, str]:
    """Fetch all containers, their real-time stats (in parallel), and KPI summary."""
    cli = _get_client(client)
    is_live, message, _ = is_docker_available(cli)

    if not is_live:
        if not allow_simulation:
            return [], empty_kpis(), False, message
        mock_list = get_mock_containers()
        return mock_list, summarize_kpis(mock_list), False, message

    try:
        status, data = cli.request("GET", "/containers/json?all=1")
        if status != 200:
            return [], empty_kpis(), False, f"컨테이너 목록 조회 실패 (HTTP {status})"

        raw_containers = json.loads(data.decode("utf-8"))
        running_ids = [
            item.get("Id", "")
            for item in raw_containers
            if (item.get("State") or "").lower() == "running" and item.get("Id")
        ]

        # Fetch stats in parallel so 5s frontend polling stays responsive even with many containers
        stats_map: Dict[str, Dict[str, Any]] = {}
        if running_ids:
            max_workers = min(8, len(running_ids))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                future_map = {
                    pool.submit(_fetch_single_container_stats, cli, cid): cid for cid in running_ids
                }
                for fut in as_completed(future_map):
                    cid = future_map[fut]
                    try:
                        stats_map[cid] = fut.result()
                    except Exception:
                        stats_map[cid] = empty_metrics()

        results: List[Dict[str, Any]] = []
        for item in raw_containers:
            cid = item.get("Id", "")
            short_id = cid[:12] if cid else ""
            raw_names = item.get("Names") or []
            name = raw_names[0].lstrip("/") if raw_names else short_id
            state = (item.get("State") or "").lower()
            created_ts = item.get("Created", 0)
            created_str = (
                datetime.fromtimestamp(created_ts, tz=timezone.utc).isoformat() if created_ts else ""
            )

            results.append(
                {
                    "id": cid,
                    "short_id": short_id,
                    "name": name,
                    "image": item.get("Image", ""),
                    "state": state,
                    "status": item.get("Status", ""),
                    "created_at": created_str,
                    "ports": parse_ports(item.get("Ports", [])),
                    "metrics": stats_map.get(cid, empty_metrics()),
                    "command": item.get("Command", ""),
                    "is_self": is_self_container(cid, name),
                    "is_simulated": False,
                }
            )

        results.sort(key=lambda c: (0 if c["state"] == "running" else 1, c["name"]))
        return results, summarize_kpis(results), True, "도커 데몬 실시간 연결 중"
    except Exception as e:
        return [], empty_kpis(), False, f"도커 통신 오류: {e}"


def control_container(
    container_id: str,
    action: str,
    client: Optional[DockerClient] = None,
) -> Tuple[bool, str]:
    """Control a container (start/stop/restart/pause/unpause) with input validation & self-protection."""
    try:
        safe_id = validate_container_id(container_id)
    except ValueError as e:
        return False, str(e)

    action = (action or "").lower().strip()
    if action not in VALID_ACTIONS:
        return False, f"지원하지 않는 동작입니다: {action}"

    cli = _get_client(client)
    is_live, _, _ = is_docker_available(cli)

    if not is_live:
        return control_mock_container(safe_id, action)

    # Self-protection check on live container before stopping/pausing
    if action in ("stop", "pause"):
        inspect_info = get_container_inspect(safe_id, client=cli, mask_env=False)
        target_name = inspect_info.get("Name", "") if isinstance(inspect_info, dict) else ""
        target_id = inspect_info.get("Id", safe_id) if isinstance(inspect_info, dict) else safe_id
        if is_self_container(target_id, target_name):
            return (
                False,
                "자체 보호: Service Viewer 대시보드 자기 자신 컨테이너는 웹 화면에서 중지하거나 일시중지할 수 없습니다.",
            )

    try:
        encoded_id = urllib.parse.quote(safe_id, safe="")
        status, data = cli.request("POST", f"/containers/{encoded_id}/{action}", timeout=15.0)
        if status in (204, 304):
            return True, f"컨테이너 {action} 성공 (HTTP {status})"
        try:
            err_msg = json.loads(data.decode("utf-8")).get("message", "")
        except Exception:
            err_msg = data.decode("utf-8", errors="replace")
        return False, f"컨테이너 {action} 실패 (HTTP {status}): {err_msg}"
    except Exception as e:
        return False, f"컨테이너 {action} 오류: {e}"


def get_container_logs(
    container_id: str,
    lines: int = 100,
    client: Optional[DockerClient] = None,
) -> str:
    """Fetch recent stdout/stderr logs from a container."""
    try:
        safe_id = validate_container_id(container_id)
    except ValueError as e:
        return str(e)

    cli = _get_client(client)
    is_live, _, _ = is_docker_available(cli)
    if not is_live:
        return get_mock_logs(safe_id)

    try:
        encoded_id = urllib.parse.quote(safe_id, safe="")
        path = f"/containers/{encoded_id}/logs?stdout=1&stderr=1&tail={int(lines)}&timestamps=1"
        status, data = cli.request("GET", path, timeout=10.0)
        if status == 200:
            return decode_docker_stream(data)
        return f"로그를 가져올 수 없습니다 (HTTP {status})"
    except Exception as e:
        return f"로그 수집 오류: {e}"


def get_container_inspect(
    container_id: str,
    client: Optional[DockerClient] = None,
    mask_env: bool = True,
) -> Dict[str, Any]:
    """Inspect detailed container configuration, mounts, networks, and masked env vars."""
    try:
        safe_id = validate_container_id(container_id)
    except ValueError as e:
        return {"error": str(e)}

    cli = _get_client(client)
    is_live, _, _ = is_docker_available(cli)
    if not is_live:
        return get_mock_inspect(safe_id)

    try:
        encoded_id = urllib.parse.quote(safe_id, safe="")
        status, data = cli.request("GET", f"/containers/{encoded_id}/json", timeout=5.0)
        if status != 200:
            return {"error": f"조회 실패 (HTTP {status})"}
        parsed = json.loads(data.decode("utf-8"))
        if mask_env and isinstance(parsed.get("Config"), dict) and isinstance(parsed["Config"].get("Env"), list):
            parsed["Config"]["Env"] = mask_sensitive_envs(parsed["Config"]["Env"])
        return parsed
    except Exception as e:
        return {"error": str(e)}


def generate_prometheus_metrics(
    allow_simulation: bool = False,
    client: Optional[DockerClient] = None,
) -> str:
    """Generate Prometheus text exposition metrics (live-only by default)."""
    containers, _, is_live, _ = get_all_containers(allow_simulation=allow_simulation, client=client)
    return format_prometheus_metrics(containers, daemon_up=is_live)
