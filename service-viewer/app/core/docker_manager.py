import os
import json
import time
import socket
import http.client
import urllib.parse
from typing import List, Dict, Tuple, Optional, Any
from datetime import datetime, timezone

DOCKER_SOCKET_DEFAULT = "/var/run/docker.sock"


class UnixSocketHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that connects via a UNIX domain socket."""
    def __init__(self, socket_path: str, timeout: float = 10.0):
        super().__init__("localhost", timeout=timeout)
        self.socket_path = socket_path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.socket_path)


class DockerClient:
    """Lightweight Docker Engine REST API Client using pure Python."""

    def __init__(self, socket_path: Optional[str] = None, host: Optional[str] = None):
        self.socket_path = socket_path or os.environ.get("DOCKER_SOCKET", DOCKER_SOCKET_DEFAULT)
        self.host = host or os.environ.get("DOCKER_HOST")

    def _get_connection(self, timeout: float = 8.0) -> http.client.HTTPConnection:
        if self.host and self.host.startswith("tcp://"):
            parsed = urllib.parse.urlparse(self.host.replace("tcp://", "http://"))
            return http.client.HTTPConnection(parsed.hostname, parsed.port or 2375, timeout=timeout)
        elif self.host and (self.host.startswith("http://") or self.host.startswith("https://")):
            parsed = urllib.parse.urlparse(self.host)
            return http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=timeout)
        else:
            return UnixSocketHTTPConnection(self.socket_path, timeout=timeout)

    def request(
        self,
        method: str,
        path: str,
        body: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 8.0,
    ) -> Tuple[int, bytes]:
        req_headers = headers or {}
        conn = self._get_connection(timeout=timeout)
        try:
            conn.request(method, path, body=body, headers=req_headers)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, data
        finally:
            conn.close()

    def ping(self) -> bool:
        try:
            status, data = self.request("GET", "/_ping", timeout=2.0)
            return status == 200 and data.strip() == b"OK"
        except Exception:
            return False

    def get_version(self) -> Dict[str, Any]:
        try:
            status, data = self.request("GET", "/version", timeout=3.0)
            if status == 200:
                return json.loads(data.decode("utf-8"))
        except Exception:
            pass
        return {}


# Global Docker Client instance
docker_client = DockerClient()


def format_bytes(size: float) -> str:
    if size <= 0:
        return "0 B"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"


def decode_docker_stream(raw_bytes: bytes) -> str:
    """Decodes Docker multiplexed log frames or plain text."""
    if not raw_bytes:
        return ""
    output = []
    i = 0
    n = len(raw_bytes)
    try:
        while i + 8 <= n:
            stream_type = raw_bytes[i]
            # Docker multiplex frame check: stream_type in (0:stdin, 1:stdout, 2:stderr) and 3 null bytes
            if stream_type not in (0, 1, 2) or raw_bytes[i + 1 : i + 4] != b"\x00\x00\x00":
                output.append(raw_bytes[i:].decode("utf-8", errors="replace"))
                return "".join(output)
            frame_len = int.from_bytes(raw_bytes[i + 4 : i + 8], byteorder="big")
            i += 8
            frame_data = raw_bytes[i : i + frame_len]
            output.append(frame_data.decode("utf-8", errors="replace"))
            i += frame_len
        if i < n:
            output.append(raw_bytes[i:].decode("utf-8", errors="replace"))
        return "".join(output)
    except Exception:
        return raw_bytes.decode("utf-8", errors="replace")


def is_docker_available() -> Tuple[bool, str, Dict[str, Any]]:
    """Checks if Docker daemon is accessible and returns daemon metadata."""
    if not os.path.exists(docker_client.socket_path) and not docker_client.host:
        return (
            False,
            f"도커 소켓 파일({docker_client.socket_path})이 존재하지 않습니다. 도커 데몬이 실행 중인지 확인하세요.",
            {},
        )

    try:
        if docker_client.ping():
            ver = docker_client.get_version()
            return True, "도커 데몬에 성공적으로 연결되었습니다.", ver
        else:
            return False, "도커 데몬 응답이 올바르지 않습니다 (ping 실패).", {}
    except PermissionError:
        return (
            False,
            f"도커 소켓 접근 권한이 없습니다. 관리자 권한(sudo ./run.sh)으로 실행하거나 'sudo usermod -aG docker {os.environ.get('USER', 'user')}' 설정을 확인하세요.",
            {},
        )
    except Exception as e:
        return False, f"도커 데몬 연결 실패: {str(e)}", {}


def calculate_cpu_percent(stats: Dict[str, Any]) -> float:
    """Calculates instantaneous CPU % from Docker stats JSON (Prometheus/cAdvisor formula)."""
    try:
        cpu_stats = stats.get("cpu_stats", {})
        precpu_stats = stats.get("precpu_stats", {})

        total_usage = cpu_stats.get("cpu_usage", {}).get("total_usage", 0)
        pre_total_usage = precpu_stats.get("cpu_usage", {}).get("total_usage", 0)
        cpu_delta = float(total_usage - pre_total_usage)

        system_usage = cpu_stats.get("system_cpu_usage", 0)
        pre_system_usage = precpu_stats.get("system_cpu_usage", 0)
        system_delta = float(system_usage - pre_system_usage)

        if system_delta > 0.0 and cpu_delta > 0.0:
            online_cpus = cpu_stats.get("online_cpus")
            if not online_cpus:
                percpu = cpu_stats.get("cpu_usage", {}).get("percpu_usage") or []
                online_cpus = len(percpu) or 1
            cpu_percent = (cpu_delta / system_delta) * float(online_cpus) * 100.0
            return round(min(cpu_percent, 100.0 * online_cpus), 2)
    except Exception:
        pass
    return 0.0


def calculate_memory_stats(stats: Dict[str, Any]) -> Tuple[int, int, float, str, str]:
    """Calculates Memory used, limit, percent, and human-readable strings."""
    try:
        mem = stats.get("memory_stats", {})
        usage = mem.get("usage", 0)
        limit = mem.get("limit", 0)

        # In cgroups v1: stats.total_inactive_file or stats.cache; in v2: inactive_file
        mem_stats = mem.get("stats", {})
        cache = mem_stats.get("inactive_file", mem_stats.get("total_inactive_file", mem_stats.get("cache", 0)))
        actual_used = max(0, usage - cache)

        mem_percent = (float(actual_used) / float(limit) * 100.0) if limit > 0 else 0.0
        return (
            actual_used,
            limit,
            round(mem_percent, 2),
            format_bytes(actual_used),
            format_bytes(limit),
        )
    except Exception:
        return 0, 0, 0.0, "0 B", "0 B"


def calculate_network_io(stats: Dict[str, Any]) -> Tuple[int, int, str, str]:
    """Calculates Network Rx / Tx bytes and formatted strings."""
    rx_bytes = 0
    tx_bytes = 0
    try:
        networks = stats.get("networks", {})
        for _, if_stats in networks.items():
            rx_bytes += if_stats.get("rx_bytes", 0)
            tx_bytes += if_stats.get("tx_bytes", 0)
    except Exception:
        pass
    return rx_bytes, tx_bytes, format_bytes(rx_bytes), format_bytes(tx_bytes)


def calculate_block_io(stats: Dict[str, Any]) -> Tuple[int, int, str, str]:
    """Calculates Block I/O Read / Write bytes and formatted strings."""
    read_bytes = 0
    write_bytes = 0
    try:
        io_entries = stats.get("blkio_stats", {}).get("io_service_bytes_recursive", []) or []
        for entry in io_entries:
            op = (entry.get("op") or "").lower()
            val = entry.get("value", 0)
            if op == "read":
                read_bytes += val
            elif op == "write":
                write_bytes += val
    except Exception:
        pass
    return read_bytes, write_bytes, format_bytes(read_bytes), format_bytes(write_bytes)


def parse_ports(port_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalizes container port bindings for UI display."""
    ports = []
    for p in port_list:
        pub = p.get("PublicPort")
        priv = p.get("PrivatePort")
        ptype = p.get("Type", "tcp")
        ip = p.get("IP", "0.0.0.0")
        if pub:
            ports.append({"display": f"{pub}:{priv}/{ptype}", "public": pub, "private": priv, "ip": ip})
        elif priv:
            ports.append({"display": f"{priv}/{ptype}", "public": None, "private": priv, "ip": None})
    return ports


# Mock data generator for simulation / preview mode
def get_mock_containers() -> List[Dict[str, Any]]:
    return [
        {
            "id": "a1b2c3d4e5f6789012345678",
            "short_id": "a1b2c3d4e5f6",
            "name": "jenkins-master",
            "image": "jenkins/jenkins:2.541.3-lts",
            "state": "running",
            "status": "Up 3 hours (healthy)",
            "created_at": "2026-10-31T10:00:00Z",
            "ports": [
                {"display": "9090:8080/tcp", "public": 9090, "private": 8080},
                {"display": "50000:50000/tcp", "public": 50000, "private": 50000},
            ],
            "metrics": {
                "cpu_percent": 14.8,
                "memory_used": 681574400,
                "memory_limit": 8589934592,
                "memory_percent": 7.93,
                "memory_used_str": "650.0 MB",
                "memory_limit_str": "8.0 GB",
                "network_rx_bytes": 15728640,
                "network_tx_bytes": 8388608,
                "network_rx_str": "15.0 MB",
                "network_tx_str": "8.0 MB",
                "block_read_bytes": 41943040,
                "block_write_bytes": 104857600,
                "block_read_str": "40.0 MB",
                "block_write_str": "100.0 MB",
                "pids": 48,
            },
            "command": "/usr/bin/tini -- /usr/local/bin/jenkins.sh",
            "is_simulated": True,
        },
        {
            "id": "b2c3d4e5f6a1789012345678",
            "short_id": "b2c3d4e5f6a1",
            "name": "postgres-db",
            "image": "postgres:16-alpine",
            "state": "running",
            "status": "Up 5 hours",
            "created_at": "2026-10-31T08:00:00Z",
            "ports": [
                {"display": "5432:5432/tcp", "public": 5432, "private": 5432},
            ],
            "metrics": {
                "cpu_percent": 2.1,
                "memory_used": 157286400,
                "memory_limit": 8589934592,
                "memory_percent": 1.83,
                "memory_used_str": "150.0 MB",
                "memory_limit_str": "8.0 GB",
                "network_rx_bytes": 5242880,
                "network_tx_bytes": 12582912,
                "network_rx_str": "5.0 MB",
                "network_tx_str": "12.0 MB",
                "block_read_bytes": 20971520,
                "block_write_bytes": 52428800,
                "block_read_str": "20.0 MB",
                "block_write_str": "50.0 MB",
                "pids": 14,
            },
            "command": "docker-entrypoint.sh postgres",
            "is_simulated": True,
        },
        {
            "id": "c3d4e5f6a1b2789012345678",
            "short_id": "c3d4e5f6a1b2",
            "name": "redis-cache",
            "image": "redis:7.2-alpine",
            "state": "running",
            "status": "Up 5 hours",
            "created_at": "2026-10-31T08:00:00Z",
            "ports": [
                {"display": "6379:6379/tcp", "public": 6379, "private": 6379},
            ],
            "metrics": {
                "cpu_percent": 0.6,
                "memory_used": 31457280,
                "memory_limit": 8589934592,
                "memory_percent": 0.37,
                "memory_used_str": "30.0 MB",
                "memory_limit_str": "8.0 GB",
                "network_rx_bytes": 3145728,
                "network_tx_bytes": 2097152,
                "network_rx_str": "3.0 MB",
                "network_tx_str": "2.0 MB",
                "block_read_bytes": 0,
                "block_write_bytes": 4194304,
                "block_read_str": "0 B",
                "block_write_str": "4.0 MB",
                "pids": 5,
            },
            "command": "docker-entrypoint.sh redis-server --appendonly yes",
            "is_simulated": True,
        },
        {
            "id": "d4e5f6a1b2c3789012345678",
            "short_id": "d4e5f6a1b2c3",
            "name": "backup-worker",
            "image": "python:3.11-slim",
            "state": "exited",
            "status": "Exited (0) 45 minutes ago",
            "created_at": "2026-10-31T06:00:00Z",
            "ports": [],
            "metrics": {
                "cpu_percent": 0.0,
                "memory_used": 0,
                "memory_limit": 8589934592,
                "memory_percent": 0.0,
                "memory_used_str": "0 B",
                "memory_limit_str": "8.0 GB",
                "network_rx_bytes": 0,
                "network_tx_bytes": 0,
                "network_rx_str": "0 B",
                "network_tx_str": "0 B",
                "block_read_bytes": 0,
                "block_write_bytes": 0,
                "block_read_str": "0 B",
                "block_write_str": "0 B",
                "pids": 0,
            },
            "command": "python backup.py --daily",
            "is_simulated": True,
        },
    ]


# Cache simulation states so user action changes persist in mock mode
_mock_state_cache = {}


def get_all_containers(allow_simulation: bool = True) -> Tuple[List[Dict[str, Any]], Dict[str, Any], bool, str]:
    """
    Fetches all containers, their real-time stats, and KPI summary.
    Returns: (containers, kpi_stats, is_live_docker, message)
    """
    is_live, message, _ = is_docker_available()

    if not is_live:
        if not allow_simulation:
            return [], {"total": 0, "running": 0, "stopped": 0, "paused": 0, "total_cpu": 0.0, "total_mem_str": "0 B"}, False, message

        # Return simulated containers with persistent states
        mock_list = get_mock_containers()
        for c in mock_list:
            cid = c["id"]
            if cid in _mock_state_cache:
                c["state"] = _mock_state_cache[cid].get("state", c["state"])
                c["status"] = _mock_state_cache[cid].get("status", c["status"])
                if c["state"] != "running":
                    c["metrics"]["cpu_percent"] = 0.0

        total_cpu = sum(c["metrics"]["cpu_percent"] for c in mock_list if c["state"] == "running")
        total_mem = sum(c["metrics"]["memory_used"] for c in mock_list if c["state"] == "running")

        kpis = {
            "total": len(mock_list),
            "running": sum(1 for c in mock_list if c["state"] == "running"),
            "stopped": sum(1 for c in mock_list if c["state"] == "exited"),
            "paused": sum(1 for c in mock_list if c["state"] == "paused"),
            "total_cpu": round(total_cpu, 1),
            "total_mem_bytes": total_mem,
            "total_mem_str": format_bytes(total_mem),
        }
        return mock_list, kpis, False, message

    # Live Docker daemon query
    try:
        status, data = docker_client.request("GET", "/containers/json?all=1")
        if status != 200:
            return [], {}, False, f"컨테이너 목록 조회 실패 (HTTP {status})"

        raw_containers = json.loads(data.decode("utf-8"))
        results = []

        total_cpu = 0.0
        total_mem = 0

        for item in raw_containers:
            cid = item.get("Id", "")
            short_id = cid[:12] if cid else ""
            raw_names = item.get("Names", [])
            name = raw_names[0].lstrip("/") if raw_names else short_id
            image = item.get("Image", "")
            state = item.get("State", "").lower()
            status_text = item.get("Status", "")
            created_timestamp = item.get("Created", 0)
            created_str = datetime.fromtimestamp(created_timestamp, tz=timezone.utc).isoformat() if created_timestamp else ""
            ports = parse_ports(item.get("Ports", []))
            command = item.get("Command", "")

            # Default metrics
            metrics = {
                "cpu_percent": 0.0,
                "memory_used": 0,
                "memory_limit": 0,
                "memory_percent": 0.0,
                "memory_used_str": "0 B",
                "memory_limit_str": "0 B",
                "network_rx_bytes": 0,
                "network_tx_bytes": 0,
                "network_rx_str": "0 B",
                "network_tx_str": "0 B",
                "block_read_bytes": 0,
                "block_write_bytes": 0,
                "block_read_str": "0 B",
                "block_write_str": "0 B",
                "pids": 0,
            }

            # If container is running, fetch instantaneous stats
            if state == "running":
                try:
                    s_status, s_data = docker_client.request("GET", f"/containers/{cid}/stats?stream=false", timeout=3.0)
                    if s_status == 200:
                        s_json = json.loads(s_data.decode("utf-8"))
                        cpu_pct = calculate_cpu_percent(s_json)
                        mem_used, mem_lim, mem_pct, mem_used_str, mem_lim_str = calculate_memory_stats(s_json)
                        net_rx, net_tx, net_rx_str, net_tx_str = calculate_network_io(s_json)
                        blk_r, blk_w, blk_r_str, blk_w_str = calculate_block_io(s_json)
                        pids = s_json.get("pids_stats", {}).get("current", 0)

                        metrics = {
                            "cpu_percent": cpu_pct,
                            "memory_used": mem_used,
                            "memory_limit": mem_lim,
                            "memory_percent": mem_pct,
                            "memory_used_str": mem_used_str,
                            "memory_limit_str": mem_lim_str,
                            "network_rx_bytes": net_rx,
                            "network_tx_bytes": net_tx,
                            "network_rx_str": net_rx_str,
                            "network_tx_str": net_tx_str,
                            "block_read_bytes": blk_r,
                            "block_write_bytes": blk_w,
                            "block_read_str": blk_r_str,
                            "block_write_str": blk_w_str,
                            "pids": pids,
                        }

                        total_cpu += cpu_pct
                        total_mem += mem_used
                except Exception:
                    pass

            results.append({
                "id": cid,
                "short_id": short_id,
                "name": name,
                "image": image,
                "state": state,
                "status": status_text,
                "created_at": created_str,
                "ports": ports,
                "metrics": metrics,
                "command": command,
                "is_simulated": False,
            })

        kpis = {
            "total": len(results),
            "running": sum(1 for c in results if c["state"] == "running"),
            "stopped": sum(1 for c in results if c["state"] == "exited"),
            "paused": sum(1 for c in results if c["state"] == "paused"),
            "total_cpu": round(total_cpu, 1),
            "total_mem_bytes": total_mem,
            "total_mem_str": format_bytes(total_mem),
        }
        return results, kpis, True, "도커 데몬 실시간 연결 중"

    except Exception as e:
        return [], {}, False, f"도커 통신 오류: {str(e)}"


def control_container(container_id: str, action: str) -> Tuple[bool, str]:
    """Controls a container: start, stop, restart, pause, unpause."""
    valid_actions = {"start", "stop", "restart", "pause", "unpause"}
    if action not in valid_actions:
        return False, f"지원하지 않는 동작입니다: {action}"

    is_live, _, _ = is_docker_available()

    if not is_live:
        # Mock mode fallback
        state_map = {
            "start": "running",
            "stop": "exited",
            "restart": "running",
            "pause": "paused",
            "unpause": "running",
        }
        status_map = {
            "start": "Up a few seconds (simulated)",
            "stop": "Exited (0) just now (simulated)",
            "restart": "Up a few seconds (simulated)",
            "pause": "Paused (simulated)",
            "unpause": "Up (simulated)",
        }
        _mock_state_cache[container_id] = {
            "state": state_map[action],
            "status": status_map[action],
        }
        return True, f"[시뮬레이션] 컨테이너 {action} 완료"

    try:
        status, data = docker_client.request("POST", f"/containers/{container_id}/{action}", timeout=15.0)
        # 204 No Content is success, 304 Not Modified is also accepted (e.g. already started/stopped)
        if status in (204, 304):
            return True, f"컨테이너 {action} 성공 (HTTP {status})"
        else:
            err_msg = ""
            try:
                err_msg = json.loads(data.decode("utf-8")).get("message", "")
            except Exception:
                err_msg = data.decode("utf-8", errors="replace")
            return False, f"컨테이너 {action} 실패 (HTTP {status}): {err_msg}"
    except Exception as e:
        return False, f"컨테이너 {action} 오류: {str(e)}"


def get_container_logs(container_id: str, lines: int = 100) -> str:
    """Fetches recent stdout/stderr logs from container."""
    is_live, _, _ = is_docker_available()

    if not is_live:
        # Mock mode simulated logs
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return (
            f"{now} [INFO] Container {container_id[:12]} bootstrap complete.\n"
            f"{now} [INFO] Service viewer Docker bridge daemon active.\n"
            f"{now} [INFO] Listening for connections on 0.0.0.0...\n"
            f"{now} [DEBUG] Healthcheck ping OK (200 OK, latency: 1.2ms)\n"
            f"{now} [INFO] Worker pool initialized with 4 background runners.\n"
            f"{now} [INFO] Metrics exporter ready for Prometheus scraping.\n"
        )

    try:
        path = f"/containers/{container_id}/logs?stdout=1&stderr=1&tail={lines}&timestamps=1"
        status, data = docker_client.request("GET", path, timeout=10.0)
        if status == 200:
            return decode_docker_stream(data)
        else:
            return f"로그를 가져올 수 없습니다 (HTTP {status})"
    except Exception as e:
        return f"로그 수집 오류: {str(e)}"


def get_container_inspect(container_id: str) -> Dict[str, Any]:
    """Inspects container detailed configuration, mounts, networks and env."""
    is_live, _, _ = is_docker_available()

    if not is_live:
        return {
            "Id": container_id,
            "Name": f"/simulated-{container_id[:8]}",
            "State": {"Status": "running", "Running": True, "Pid": 12345},
            "Config": {
                "Image": "sample:latest",
                "Env": ["PATH=/usr/local/bin:/usr/bin", "ENV=production", "PORT=8080"],
                "Cmd": ["/usr/bin/entrypoint.sh"],
                "WorkingDir": "/app",
            },
            "NetworkSettings": {
                "IPAddress": "172.17.0.2",
                "Gateway": "172.17.0.1",
                "Ports": {"8080/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}]},
            },
            "Mounts": [
                {"Type": "volume", "Source": "app_data", "Destination": "/data", "Mode": "rw"}
            ],
            "is_simulated": True,
        }

    try:
        status, data = docker_client.request("GET", f"/containers/{container_id}/json", timeout=5.0)
        if status == 200:
            return json.loads(data.decode("utf-8"))
        return {"error": f"조회 실패 (HTTP {status})"}
    except Exception as e:
        return {"error": str(e)}


def generate_prometheus_metrics() -> str:
    """
    Generates standard Prometheus text-based exposition metrics format.
    Can be scraped directly by Prometheus server at /metrics.
    """
    containers, _, _, _ = get_all_containers(allow_simulation=True)
    lines = [
        "# HELP docker_container_status Current status of the container (1=running, 0=not running)",
        "# TYPE docker_container_status gauge",
    ]

    for c in containers:
        name = c["name"]
        cid = c["short_id"]
        image = c["image"]
        state = c["state"]
        is_running = 1 if state == "running" else 0
        lines.append(f'docker_container_status{{name="{name}",id="{cid}",image="{image}",state="{state}"}} {is_running}')

    lines.append("# HELP docker_container_cpu_percentage Container CPU usage percentage")
    lines.append("# TYPE docker_container_cpu_percentage gauge")
    for c in containers:
        name = c["name"]
        cid = c["short_id"]
        cpu = c.get("metrics", {}).get("cpu_percent", 0.0)
        lines.append(f'docker_container_cpu_percentage{{name="{name}",id="{cid}"}} {cpu}')

    lines.append("# HELP docker_container_memory_usage_bytes Container memory usage in bytes")
    lines.append("# TYPE docker_container_memory_usage_bytes gauge")
    for c in containers:
        name = c["name"]
        cid = c["short_id"]
        mem = c.get("metrics", {}).get("memory_used", 0)
        lines.append(f'docker_container_memory_usage_bytes{{name="{name}",id="{cid}"}} {mem}')

    lines.append("# HELP docker_container_memory_limit_bytes Container memory limit in bytes")
    lines.append("# TYPE docker_container_memory_limit_bytes gauge")
    for c in containers:
        name = c["name"]
        cid = c["short_id"]
        mem_limit = c.get("metrics", {}).get("memory_limit", 0)
        lines.append(f'docker_container_memory_limit_bytes{{name="{name}",id="{cid}"}} {mem_limit}')

    lines.append("# HELP docker_container_network_rx_bytes Network bytes received")
    lines.append("# TYPE docker_container_network_rx_bytes counter")
    for c in containers:
        name = c["name"]
        cid = c["short_id"]
        rx = c.get("metrics", {}).get("network_rx_bytes", 0)
        lines.append(f'docker_container_network_rx_bytes{{name="{name}",id="{cid}"}} {rx}')

    lines.append("# HELP docker_container_network_tx_bytes Network bytes transmitted")
    lines.append("# TYPE docker_container_network_tx_bytes counter")
    for c in containers:
        name = c["name"]
        cid = c["short_id"]
        tx = c.get("metrics", {}).get("network_tx_bytes", 0)
        lines.append(f'docker_container_network_tx_bytes{{name="{name}",id="{cid}"}} {tx}')

    lines.append("")
    return "\n".join(lines)

