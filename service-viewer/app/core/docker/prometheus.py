"""Prometheus text exposition formatter for Docker container metrics."""

from typing import Any, Dict, List


def escape_label_value(value: Any) -> str:
    """Escape label values per Prometheus text exposition format specification."""
    return (
        str(value if value is not None else "")
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace('"', '\\"')
    )


def format_prometheus_metrics(containers: List[Dict[str, Any]], daemon_up: bool) -> str:
    """Render live container metrics in Prometheus 0.0.4 text format."""
    lines = [
        "# HELP docker_daemon_up Whether the Docker daemon is reachable (1=up, 0=down)",
        "# TYPE docker_daemon_up gauge",
        f"docker_daemon_up {1 if daemon_up else 0}",
        "# HELP docker_container_status Current status of the container (1=running, 0=not running)",
        "# TYPE docker_container_status gauge",
    ]

    for c in containers:
        name = escape_label_value(c.get("name", ""))
        cid = escape_label_value(c.get("short_id", ""))
        image = escape_label_value(c.get("image", ""))
        state = escape_label_value(c.get("state", ""))
        is_running = 1 if c.get("state") == "running" else 0
        lines.append(
            f'docker_container_status{{name="{name}",id="{cid}",image="{image}",state="{state}"}} {is_running}'
        )

    metric_specs = [
        ("docker_container_cpu_percentage", "gauge", "Container CPU usage percentage", "cpu_percent", 0.0),
        ("docker_container_memory_usage_bytes", "gauge", "Container memory usage in bytes", "memory_used", 0),
        ("docker_container_memory_limit_bytes", "gauge", "Container memory limit in bytes", "memory_limit", 0),
        ("docker_container_network_rx_bytes", "counter", "Network bytes received", "network_rx_bytes", 0),
        ("docker_container_network_tx_bytes", "counter", "Network bytes transmitted", "network_tx_bytes", 0),
        ("docker_container_block_read_bytes", "counter", "Block I/O bytes read", "block_read_bytes", 0),
        ("docker_container_block_write_bytes", "counter", "Block I/O bytes written", "block_write_bytes", 0),
    ]

    for metric_name, metric_type, help_text, field_key, default_val in metric_specs:
        lines.append(f"# HELP {metric_name} {help_text}")
        lines.append(f"# TYPE {metric_name} {metric_type}")
        for c in containers:
            name = escape_label_value(c.get("name", ""))
            cid = escape_label_value(c.get("short_id", ""))
            val = (c.get("metrics") or {}).get(field_key, default_val)
            lines.append(f'{metric_name}{{name="{name}",id="{cid}"}} {val}')

    lines.append("")
    return "\n".join(lines)
