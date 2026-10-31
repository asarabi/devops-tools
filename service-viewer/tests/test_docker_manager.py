import sys
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core import docker_manager


def test_docker_manager_core():
    print("\n--- 1. Testing Docker Manager Core ---")
    
    # 1. Availability check
    is_avail, msg, ver = docker_manager.is_docker_available()
    print(f"Docker availability: {is_avail} ({msg})")
    assert isinstance(is_avail, bool)

    # 2. Containers list (simulation fallback check)
    containers, kpis, is_live, note = docker_manager.get_all_containers(allow_simulation=True)
    print(f"Containers found: {len(containers)}, Live Docker: {is_live}")
    print(f"KPIs: {kpis}")
    assert len(containers) > 0
    assert "total" in kpis
    assert "running" in kpis
    assert "total_cpu" in kpis

    # 3. Verify container structure & Prometheus metrics
    sample = containers[0]
    assert "id" in sample
    assert "name" in sample
    assert "image" in sample
    assert "state" in sample
    assert "metrics" in sample
    metrics = sample["metrics"]
    assert "cpu_percent" in metrics
    assert "memory_used" in metrics
    assert "memory_limit" in metrics
    assert "network_rx_str" in metrics
    print(f"Sample container: {sample['name']} (CPU: {metrics['cpu_percent']}%, RAM: {metrics['memory_used_str']})")

    # 4. Container control (start/stop/restart/pause/unpause)
    target_id = sample["id"]
    ok, act_msg = docker_manager.control_container(target_id, "restart")
    assert ok is True
    print(f"Control container (restart): {act_msg}")

    ok, act_msg = docker_manager.control_container(target_id, "pause")
    assert ok is True
    print(f"Control container (pause): {act_msg}")

    ok, act_msg = docker_manager.control_container(target_id, "unpause")
    assert ok is True
    print(f"Control container (unpause): {act_msg}")

    # 5. Container logs
    logs = docker_manager.get_container_logs(target_id, lines=20)
    assert len(logs) > 0
    print(f"Container logs retrieved ({len(logs)} chars): OK")

    # 6. Container inspect
    inspect_data = docker_manager.get_container_inspect(target_id)
    assert "Config" in inspect_data or "Id" in inspect_data
    print("Container inspect: OK")

    # 7. Prometheus Exposition Format
    prom_text = docker_manager.generate_prometheus_metrics()
    assert "docker_container_cpu_percentage" in prom_text
    assert "docker_container_memory_usage_bytes" in prom_text
    assert "docker_container_status" in prom_text
    print("Prometheus metrics export: OK")
    print("Core Docker Manager tests PASSED!")


if __name__ == "__main__":
    test_docker_manager_core()

