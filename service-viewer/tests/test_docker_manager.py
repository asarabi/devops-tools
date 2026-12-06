"""Safe unit tests for Docker monitoring, metrics, self-protection, and Prometheus exporter."""

import http.client
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core import docker_manager  # noqa: E402
from app.core.docker.client import DockerClient, validate_container_id  # noqa: E402
from app.core.docker.metrics import (  # noqa: E402
    calculate_block_io,
    calculate_cpu_percent,
    calculate_memory_stats,
    calculate_network_io,
    decode_docker_stream,
    parse_ports,
    summarize_kpis,
)
from app.core.docker.prometheus import escape_label_value, format_prometheus_metrics  # noqa: E402


class TestDockerValidationAndClient(unittest.TestCase):
    def test_validate_container_id_accepts_valid(self):
        self.assertEqual(validate_container_id("a1b2c3d4e5f6"), "a1b2c3d4e5f6")
        self.assertEqual(validate_container_id("my_app-1.0"), "my_app-1.0")

    def test_validate_container_id_rejects_injection(self):
        for bad in ("", "../etc/passwd", "abc/stop", "abc?force=1", "-flag", "abc def", "a..b"):
            with self.assertRaises(ValueError):
                validate_container_id(bad)

    def test_https_connection_uses_https_connection(self):
        cli = DockerClient(host="https://docker.internal:2376")
        conn = cli._get_connection()
        self.assertIsInstance(conn, http.client.HTTPSConnection)
        self.assertEqual(conn.port, 2376)

        cli_default = DockerClient(host="https://docker.internal")
        conn_default = cli_default._get_connection()
        self.assertIsInstance(conn_default, http.client.HTTPSConnection)
        self.assertEqual(conn_default.port, 443)

    def test_permission_error_propagates_to_availability_message(self):
        mock_cli = MagicMock(spec=DockerClient)
        mock_cli.host = "tcp://127.0.0.1:2375"
        mock_cli.socket_path = "/var/run/docker.sock"
        mock_cli.ping.side_effect = PermissionError("denied")

        available, msg, ver = docker_manager.is_docker_available(client=mock_cli)
        self.assertFalse(available)
        self.assertIn("usermod -aG docker", msg)
        self.assertEqual(ver, {})


class TestDockerMetricsMath(unittest.TestCase):
    def test_calculate_cpu_percent(self):
        stats = {
            "cpu_stats": {
                "cpu_usage": {"total_usage": 200_000_000},
                "system_cpu_usage": 2_000_000_000,
                "online_cpus": 4,
            },
            "precpu_stats": {
                "cpu_usage": {"total_usage": 100_000_000},
                "system_cpu_usage": 1_000_000_000,
            },
        }
        # delta 100M / 1000M * 4 * 100 = 40.0%
        self.assertEqual(calculate_cpu_percent(stats), 40.0)

    def test_calculate_memory_stats_excludes_cache(self):
        stats = {
            "memory_stats": {
                "usage": 300 * 1024 * 1024,
                "limit": 1024 * 1024 * 1024,
                "stats": {"inactive_file": 100 * 1024 * 1024},
            }
        }
        used, limit, pct, used_str, limit_str = calculate_memory_stats(stats)
        self.assertEqual(used, 200 * 1024 * 1024)
        self.assertEqual(limit, 1024 * 1024 * 1024)
        self.assertAlmostEqual(pct, 19.53, places=2)
        self.assertEqual(used_str, "200.0 MB")
        self.assertEqual(limit_str, "1.0 GB")

    def test_network_and_block_io(self):
        stats = {
            "networks": {
                "eth0": {"rx_bytes": 1024, "tx_bytes": 2048},
                "eth1": {"rx_bytes": 1024, "tx_bytes": 0},
            },
            "blkio_stats": {
                "io_service_bytes_recursive": [
                    {"op": "Read", "value": 4096},
                    {"op": "Write", "value": 8192},
                ]
            },
        }
        rx, tx, rx_s, tx_s = calculate_network_io(stats)
        self.assertEqual((rx, tx, rx_s, tx_s), (2048, 2048, "2.0 KB", "2.0 KB"))
        rd, wr, rd_s, wr_s = calculate_block_io(stats)
        self.assertEqual((rd, wr, rd_s, wr_s), (4096, 8192, "4.0 KB", "8.0 KB"))

    def test_decode_multiplexed_stream(self):
        payload = b"hello world\n"
        frame = bytes([1, 0, 0, 0]) + len(payload).to_bytes(4, "big") + payload
        self.assertEqual(decode_docker_stream(frame), "hello world\n")
        self.assertEqual(decode_docker_stream(b"plain log"), "plain log")

    def test_parse_ports_deduplicates_ipv4_ipv6(self):
        ports = parse_ports(
            [
                {"IP": "0.0.0.0", "PublicPort": 8080, "PrivatePort": 80, "Type": "tcp"},
                {"IP": "::", "PublicPort": 8080, "PrivatePort": 80, "Type": "tcp"},
                {"PrivatePort": 443, "Type": "tcp"},
            ]
        )
        self.assertEqual(len(ports), 2)
        self.assertEqual(ports[0]["display"], "8080:80/tcp")
        self.assertEqual(ports[1]["display"], "443/tcp")

    def test_summarize_kpis_counts_non_running_non_paused_as_stopped(self):
        kpis = summarize_kpis(
            [
                {"state": "running", "metrics": {"cpu_percent": 10.0, "memory_used": 1024}},
                {"state": "paused", "metrics": {"cpu_percent": 5.0, "memory_used": 2048}},
                {"state": "exited", "metrics": {}},
                {"state": "created", "metrics": {}},
            ]
        )
        self.assertEqual(kpis["total"], 4)
        self.assertEqual(kpis["running"], 1)
        self.assertEqual(kpis["paused"], 1)
        self.assertEqual(kpis["stopped"], 2)
        self.assertEqual(kpis["total_cpu"], 10.0)
        self.assertEqual(kpis["total_mem_bytes"], 1024)


class TestDockerManagerMockedAndLive(unittest.TestCase):
    def setUp(self):
        docker_manager.reset_mock_state()

    def tearDown(self):
        docker_manager.reset_mock_state()

    @patch("app.core.docker.manager.is_docker_available", return_value=(False, "daemon down", {}))
    def test_simulation_mode_and_self_protection(self, _mock_avail):
        containers, kpis, is_live, _ = docker_manager.get_all_containers(allow_simulation=True)
        self.assertFalse(is_live)
        self.assertGreaterEqual(len(containers), 4)
        self.assertEqual(kpis["total"], len(containers))

        self_c = next(c for c in containers if c.get("is_self"))
        ok_stop, msg_stop = docker_manager.control_container(self_c["id"], "stop")
        self.assertFalse(ok_stop)
        self.assertIn("자체 보호", msg_stop)

        ok_pause, _ = docker_manager.control_container(self_c["id"], "pause")
        self.assertFalse(ok_pause)

        ok_restart, _ = docker_manager.control_container(self_c["id"], "restart")
        self.assertTrue(ok_restart)

        # Reject unknown container id in simulation
        ok_unknown, _ = docker_manager.control_container("nonexistent123", "start")
        self.assertFalse(ok_unknown)

    @patch("app.core.docker.manager.is_docker_available", return_value=(False, "daemon down", {}))
    def test_prometheus_defaults_to_live_only(self, _mock_avail):
        metrics_text = docker_manager.generate_prometheus_metrics()
        self.assertIn("docker_daemon_up 0", metrics_text)
        self.assertNotIn("jenkins-master", metrics_text)

    def test_prometheus_label_escaping(self):
        self.assertEqual(escape_label_value('a"b\\c\nd'), 'a\\"b\\\\c\\nd')
        out = format_prometheus_metrics(
            [
                {
                    "name": 'bad"name',
                    "short_id": "1234567890ab",
                    "image": "repo/img:1",
                    "state": "running",
                    "metrics": {"cpu_percent": 1.5, "memory_used": 100, "memory_limit": 200},
                }
            ],
            daemon_up=True,
        )
        self.assertIn('docker_daemon_up 1', out)
        self.assertIn('name="bad\\"name"', out)

    def test_mask_sensitive_envs(self):
        envs = [
            "PATH=/usr/bin",
            "DB_PASSWORD=supersecret",
            "API_TOKEN=tok123",
            "NORMAL_VAR=hello",
        ]
        masked = docker_manager.mask_sensitive_envs(envs)
        self.assertEqual(masked[0], "PATH=/usr/bin")
        self.assertIn("masked", masked[1])
        self.assertNotIn("supersecret", masked[1])
        self.assertIn("masked", masked[2])
        self.assertEqual(masked[3], "NORMAL_VAR=hello")

    def test_live_container_list_and_inspect_with_mock_client(self):
        mock_cli = MagicMock(spec=DockerClient)
        mock_cli.host = "tcp://127.0.0.1:2375"
        mock_cli.socket_path = "/var/run/docker.sock"
        mock_cli.ping.return_value = True
        mock_cli.get_version.return_value = {"Version": "27.0.0"}

        raw_list = [
            {
                "Id": "1111222233334444",
                "Names": ["/web-app"],
                "Image": "nginx:alpine",
                "State": "running",
                "Status": "Up 1 hour",
                "Created": 1700000000,
                "Ports": [{"PublicPort": 8080, "PrivatePort": 80, "Type": "tcp"}],
                "Command": "nginx -g 'daemon off;'",
            }
        ]
        raw_stats = {
            "cpu_stats": {
                "cpu_usage": {"total_usage": 150},
                "system_cpu_usage": 1000,
                "online_cpus": 2,
            },
            "precpu_stats": {"cpu_usage": {"total_usage": 50}, "system_cpu_usage": 500},
            "memory_stats": {"usage": 2048, "limit": 8192, "stats": {"inactive_file": 1024}},
            "networks": {"eth0": {"rx_bytes": 100, "tx_bytes": 200}},
            "blkio_stats": {"io_service_bytes_recursive": []},
            "pids_stats": {"current": 4},
        }
        raw_inspect = {
            "Id": "1111222233334444",
            "Name": "/web-app",
            "Config": {"Env": ["APP_SECRET=xyz", "PORT=80"]},
        }

        def fake_request(method, path, **kwargs):
            if path == "/containers/json?all=1":
                return 200, json.dumps(raw_list).encode("utf-8")
            if path.endswith("/stats?stream=false"):
                return 200, json.dumps(raw_stats).encode("utf-8")
            if path.endswith("/json"):
                return 200, json.dumps(raw_inspect).encode("utf-8")
            return 404, b""

        mock_cli.request.side_effect = fake_request

        containers, kpis, is_live, _ = docker_manager.get_all_containers(client=mock_cli)
        self.assertTrue(is_live)
        self.assertEqual(len(containers), 1)
        self.assertEqual(containers[0]["name"], "web-app")
        self.assertEqual(containers[0]["metrics"]["cpu_percent"], 40.0)
        self.assertEqual(kpis["running"], 1)

        inspected = docker_manager.get_container_inspect("1111222233334444", client=mock_cli)
        self.assertNotIn("xyz", inspected["Config"]["Env"][0])
        self.assertEqual(inspected["Config"]["Env"][1], "PORT=80")


if __name__ == "__main__":
    unittest.main()
