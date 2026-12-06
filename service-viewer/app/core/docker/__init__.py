"""Docker monitoring and control subpackage."""

from .client import DockerClient, UnixSocketHTTPConnection, validate_container_id
from .manager import (
    control_container,
    docker_client,
    generate_prometheus_metrics,
    get_all_containers,
    get_container_inspect,
    get_container_logs,
    is_docker_available,
    is_self_container,
    mask_sensitive_envs,
)
from .metrics import (
    calculate_block_io,
    calculate_cpu_percent,
    calculate_memory_stats,
    calculate_network_io,
    decode_docker_stream,
    empty_kpis,
    empty_metrics,
    parse_container_stats,
    parse_ports,
    summarize_kpis,
)
from .prometheus import escape_label_value, format_prometheus_metrics
from .simulation import get_mock_containers, reset_mock_state

__all__ = [
    "DockerClient",
    "UnixSocketHTTPConnection",
    "validate_container_id",
    "docker_client",
    "is_docker_available",
    "is_self_container",
    "mask_sensitive_envs",
    "get_all_containers",
    "control_container",
    "get_container_logs",
    "get_container_inspect",
    "generate_prometheus_metrics",
    "calculate_cpu_percent",
    "calculate_memory_stats",
    "calculate_network_io",
    "calculate_block_io",
    "decode_docker_stream",
    "empty_metrics",
    "empty_kpis",
    "parse_container_stats",
    "parse_ports",
    "summarize_kpis",
    "escape_label_value",
    "format_prometheus_metrics",
    "get_mock_containers",
    "reset_mock_state",
]
