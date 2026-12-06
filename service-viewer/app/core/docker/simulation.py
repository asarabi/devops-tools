"""Simulation/mock fixtures used when Docker daemon is unavailable and simulation is enabled."""

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from .metrics import empty_metrics

_BASE_MOCK_CONTAINERS: List[Dict[str, Any]] = [
    {
        "id": "e5f6a1b2c3d4789012345678",
        "short_id": "e5f6a1b2c3d4",
        "name": "service-viewer",
        "image": "service-viewer:latest",
        "state": "running",
        "status": "Up 2 hours (healthy)",
        "created_at": "2026-10-31T11:00:00Z",
        "ports": [{"display": "8082:8082/tcp", "public": 8082, "private": 8082, "ip": "127.0.0.1"}],
        "metrics": {
            "cpu_percent": 0.4,
            "memory_used": 47185920,
            "memory_limit": 8589934592,
            "memory_percent": 0.55,
            "memory_used_str": "45.0 MB",
            "memory_limit_str": "8.0 GB",
            "network_rx_bytes": 2097152,
            "network_tx_bytes": 4194304,
            "network_rx_str": "2.0 MB",
            "network_tx_str": "4.0 MB",
            "block_read_bytes": 1048576,
            "block_write_bytes": 524288,
            "block_read_str": "1.0 MB",
            "block_write_str": "512.0 KB",
            "pids": 6,
        },
        "command": "python3 run.py",
        "is_self": True,
        "is_simulated": True,
    },
    {
        "id": "a1b2c3d4e5f6789012345678",
        "short_id": "a1b2c3d4e5f6",
        "name": "jenkins-master",
        "image": "jenkins/jenkins:2.541.3-lts-jdk17",
        "state": "running",
        "status": "Up 3 hours (healthy)",
        "created_at": "2026-10-31T10:00:00Z",
        "ports": [
            {"display": "9090:8080/tcp", "public": 9090, "private": 8080, "ip": "0.0.0.0"},
            {"display": "50000:50000/tcp", "public": 50000, "private": 50000, "ip": "0.0.0.0"},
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
        "is_self": False,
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
        "ports": [{"display": "5432:5432/tcp", "public": 5432, "private": 5432, "ip": "0.0.0.0"}],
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
        "is_self": False,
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
        "ports": [{"display": "6379:6379/tcp", "public": 6379, "private": 6379, "ip": "0.0.0.0"}],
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
        "is_self": False,
        "is_simulated": True,
    },
    {
        "id": "d4e5f6a1b2c3789012345678",
        "short_id": "d4e5f6a1b2c3",
        "name": "backup-worker",
        "image": "python:3.12-slim",
        "state": "exited",
        "status": "Exited (0) 45 minutes ago",
        "created_at": "2026-10-31T06:00:00Z",
        "ports": [],
        "metrics": empty_metrics(),
        "command": "python backup.py --daily",
        "is_self": False,
        "is_simulated": True,
    },
]

_mock_state_cache: Dict[str, Dict[str, str]] = {}


def reset_mock_state() -> None:
    _mock_state_cache.clear()


def get_mock_containers() -> List[Dict[str, Any]]:
    containers = deepcopy(_BASE_MOCK_CONTAINERS)
    for c in containers:
        cid = c["id"]
        if cid in _mock_state_cache:
            c["state"] = _mock_state_cache[cid]["state"]
            c["status"] = _mock_state_cache[cid]["status"]
            if c["state"] == "exited":
                c["metrics"] = empty_metrics()
            elif c["state"] == "paused":
                c["metrics"]["cpu_percent"] = 0.0
            elif c["state"] == "running" and c["metrics"]["memory_used"] == 0:
                c["metrics"].update(
                    {
                        "cpu_percent": 1.2,
                        "memory_used": 33554432,
                        "memory_limit": 8589934592,
                        "memory_percent": 0.39,
                        "memory_used_str": "32.0 MB",
                        "memory_limit_str": "8.0 GB",
                        "pids": 3,
                    }
                )
    return containers


def find_mock_container(container_id: str) -> Dict[str, Any] | None:
    for c in _BASE_MOCK_CONTAINERS:
        if container_id in (c["id"], c["short_id"], c["name"]):
            return c
    return None


def control_mock_container(container_id: str, action: str) -> Tuple[bool, str]:
    target = find_mock_container(container_id)
    if not target:
        return False, f"[시뮬레이션] 존재하지 않는 컨테이너입니다: {container_id}"

    if target.get("is_self") and action in ("stop", "pause"):
        return (
            False,
            "자체 보호: Service Viewer 대시보드 자기 자신 컨테이너는 웹 화면에서 중지하거나 일시중지할 수 없습니다.",
        )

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
    _mock_state_cache[target["id"]] = {
        "state": state_map[action],
        "status": status_map[action],
    }
    return True, f"[시뮬레이션] 컨테이너 {target['name']} {action} 완료"


def get_mock_logs(container_id: str) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return (
        f"{now} [INFO] Container {container_id[:12]} bootstrap complete.\n"
        f"{now} [INFO] Service viewer Docker bridge daemon active.\n"
        f"{now} [INFO] Listening for connections on 0.0.0.0...\n"
        f"{now} [DEBUG] Healthcheck ping OK (200 OK, latency: 1.2ms)\n"
        f"{now} [INFO] Metrics exporter ready for Prometheus scraping.\n"
    )


def get_mock_inspect(container_id: str) -> Dict[str, Any]:
    target = find_mock_container(container_id)
    name = target["name"] if target else f"simulated-{container_id[:8]}"
    image = target["image"] if target else "sample:latest"
    state = target["state"] if target else "running"
    return {
        "Id": target["id"] if target else container_id,
        "Name": f"/{name}",
        "State": {"Status": state, "Running": state == "running", "Pid": 12345 if state == "running" else 0},
        "Config": {
            "Image": image,
            "Env": ["PATH=/usr/local/bin:/usr/bin", "ENV=production", "PORT=8080"],
            "Cmd": [target["command"]] if target else ["/usr/bin/entrypoint.sh"],
            "WorkingDir": "/app",
        },
        "NetworkSettings": {
            "IPAddress": "172.17.0.2",
            "Gateway": "172.17.0.1",
            "Ports": {"8080/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}]},
        },
        "Mounts": [{"Type": "volume", "Source": "app_data", "Destination": "/data", "Mode": "rw"}],
        "is_simulated": True,
    }
