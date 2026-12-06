"""Pure calculation & parsing functions for Docker container metrics and logs."""

from typing import Any, Dict, List, Tuple

from ..formatting import format_bytes


def empty_metrics() -> Dict[str, Any]:
    return {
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


def empty_kpis() -> Dict[str, Any]:
    return {
        "total": 0,
        "running": 0,
        "stopped": 0,
        "paused": 0,
        "total_cpu": 0.0,
        "total_mem_bytes": 0,
        "total_mem_str": "0 B",
    }


def summarize_kpis(containers: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute consistent KPI summary across all container states."""
    running = sum(1 for c in containers if c.get("state") == "running")
    paused = sum(1 for c in containers if c.get("state") == "paused")
    stopped = sum(1 for c in containers if c.get("state") not in ("running", "paused"))
    total_cpu = sum(
        float(c.get("metrics", {}).get("cpu_percent", 0.0))
        for c in containers
        if c.get("state") == "running"
    )
    total_mem = sum(
        int(c.get("metrics", {}).get("memory_used", 0))
        for c in containers
        if c.get("state") == "running"
    )
    return {
        "total": len(containers),
        "running": running,
        "stopped": stopped,
        "paused": paused,
        "total_cpu": round(total_cpu, 1),
        "total_mem_bytes": total_mem,
        "total_mem_str": format_bytes(total_mem),
    }


def decode_docker_stream(raw_bytes: bytes) -> str:
    """Decode Docker multiplexed log frames (8-byte header) or plain UTF-8 text."""
    if not raw_bytes:
        return ""
    output: List[str] = []
    i = 0
    n = len(raw_bytes)
    try:
        while i + 8 <= n:
            stream_type = raw_bytes[i]
            if stream_type not in (0, 1, 2) or raw_bytes[i + 1 : i + 4] != b"\x00\x00\x00":
                output.append(raw_bytes[i:].decode("utf-8", errors="replace"))
                return "".join(output)
            frame_len = int.from_bytes(raw_bytes[i + 4 : i + 8], byteorder="big")
            i += 8
            output.append(raw_bytes[i : i + frame_len].decode("utf-8", errors="replace"))
            i += frame_len
        if i < n:
            output.append(raw_bytes[i:].decode("utf-8", errors="replace"))
        return "".join(output)
    except Exception:
        return raw_bytes.decode("utf-8", errors="replace")


def calculate_cpu_percent(stats: Dict[str, Any]) -> float:
    """Calculate instantaneous CPU % using Docker/cAdvisor formula."""
    try:
        cpu_stats = stats.get("cpu_stats") or {}
        precpu_stats = stats.get("precpu_stats") or {}

        total_usage = (cpu_stats.get("cpu_usage") or {}).get("total_usage", 0)
        pre_total_usage = (precpu_stats.get("cpu_usage") or {}).get("total_usage", 0)
        cpu_delta = float(total_usage - pre_total_usage)

        system_usage = cpu_stats.get("system_cpu_usage", 0)
        pre_system_usage = precpu_stats.get("system_cpu_usage", 0)
        system_delta = float(system_usage - pre_system_usage)

        if system_delta > 0.0 and cpu_delta > 0.0:
            online_cpus = cpu_stats.get("online_cpus")
            if not online_cpus:
                percpu = (cpu_stats.get("cpu_usage") or {}).get("percpu_usage") or []
                online_cpus = len(percpu) or 1
            cpu_percent = (cpu_delta / system_delta) * float(online_cpus) * 100.0
            return round(min(cpu_percent, 100.0 * online_cpus), 2)
    except Exception:
        pass
    return 0.0


def calculate_memory_stats(stats: Dict[str, Any]) -> Tuple[int, int, float, str, str]:
    """Calculate actual memory used (excluding page cache), limit, and percentage."""
    try:
        mem = stats.get("memory_stats") or {}
        usage = int(mem.get("usage", 0) or 0)
        limit = int(mem.get("limit", 0) or 0)

        mem_stats = mem.get("stats") or {}
        cache = int(
            mem_stats.get(
                "inactive_file",
                mem_stats.get("total_inactive_file", mem_stats.get("cache", 0)),
            )
            or 0
        )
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
    """Sum Rx and Tx bytes across all container network interfaces."""
    rx_bytes = 0
    tx_bytes = 0
    try:
        for if_stats in (stats.get("networks") or {}).values():
            rx_bytes += int(if_stats.get("rx_bytes", 0) or 0)
            tx_bytes += int(if_stats.get("tx_bytes", 0) or 0)
    except Exception:
        pass
    return rx_bytes, tx_bytes, format_bytes(rx_bytes), format_bytes(tx_bytes)


def calculate_block_io(stats: Dict[str, Any]) -> Tuple[int, int, str, str]:
    """Sum block I/O read and write bytes from blkio_stats."""
    read_bytes = 0
    write_bytes = 0
    try:
        io_entries = (stats.get("blkio_stats") or {}).get("io_service_bytes_recursive") or []
        for entry in io_entries:
            op = (entry.get("op") or "").lower()
            val = int(entry.get("value", 0) or 0)
            if op == "read":
                read_bytes += val
            elif op == "write":
                write_bytes += val
    except Exception:
        pass
    return read_bytes, write_bytes, format_bytes(read_bytes), format_bytes(write_bytes)


def parse_container_stats(stats_json: Dict[str, Any]) -> Dict[str, Any]:
    """Convert raw Docker `/stats?stream=false` JSON into normalized metrics dict."""
    cpu_pct = calculate_cpu_percent(stats_json)
    mem_used, mem_lim, mem_pct, mem_used_str, mem_lim_str = calculate_memory_stats(stats_json)
    net_rx, net_tx, net_rx_str, net_tx_str = calculate_network_io(stats_json)
    blk_r, blk_w, blk_r_str, blk_w_str = calculate_block_io(stats_json)
    pids = int((stats_json.get("pids_stats") or {}).get("current", 0) or 0)
    return {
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


def parse_ports(port_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalize container port bindings for UI display (deduplicating IPv4/IPv6 duplicates)."""
    ports: List[Dict[str, Any]] = []
    seen = set()
    for p in port_list or []:
        pub = p.get("PublicPort")
        priv = p.get("PrivatePort")
        ptype = p.get("Type", "tcp")
        ip = p.get("IP", "0.0.0.0")
        if pub:
            display = f"{pub}:{priv}/{ptype}"
            if display not in seen:
                seen.add(display)
                ports.append({"display": display, "public": pub, "private": priv, "ip": ip})
        elif priv:
            display = f"{priv}/{ptype}"
            if display not in seen:
                seen.add(display)
                ports.append({"display": display, "public": None, "private": priv, "ip": None})
    return ports
