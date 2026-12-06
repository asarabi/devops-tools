"""Safe unit tests for Service Viewer systemd manager and FastAPI endpoints."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core import systemd  # noqa: E402
from app.core.formatting import format_bytes  # noqa: E402


class TestSystemdValidationAndSafety(unittest.TestCase):
    def test_normalize_service_name_valid(self):
        self.assertEqual(systemd.normalize_service_name("my-app"), "my-app.service")
        self.assertEqual(systemd.normalize_service_name("worker@1.service"), "worker@1.service")

    def test_normalize_service_name_rejects_traversal_and_flags(self):
        for bad in (
            "",
            "../etc/shadow",
            "/tmp/evil.service",
            "-flag",
            "--help",
            "foo/bar",
            "bad name",
            "a..b.service",
        ):
            with self.assertRaises(ValueError):
                systemd.normalize_service_name(bad)

    def test_self_protection_blocks_stop_disable_write_delete(self):
        ok_stop, msg_stop = systemd.control_service("service-viewer.service", "stop")
        self.assertFalse(ok_stop)
        self.assertIn("자체 보호", msg_stop)

        ok_dis, _ = systemd.control_service("service-viewer", "disable")
        self.assertFalse(ok_dis)

        ok_del, msg_del = systemd.delete_service_unit("service-viewer.service")
        self.assertFalse(ok_del)
        self.assertIn("자체 보호", msg_del)

        ok_write, msg_write = systemd.write_unit_file("service-viewer.service", "[Unit]\n")
        self.assertFalse(ok_write)
        self.assertIn("자체 보호", msg_write)

    def test_template_generation_and_injection_rejection(self):
        tpl = systemd.generate_service_template(
            service_name="demo-worker",
            description="Demo Background Worker",
            exec_start="/usr/bin/python3 /opt/worker/main.py",
            working_dir="/opt/worker",
            user="appuser",
            restart="on-failure",
            env_vars=["ENV=production", "PORT=8085"],
        )
        self.assertIn("Description=Demo Background Worker", tpl)
        self.assertIn("User=appuser", tpl)
        self.assertIn("WorkingDirectory=/opt/worker", tpl)
        self.assertIn("Environment=ENV=production", tpl)
        self.assertIn("ExecStart=/usr/bin/python3 /opt/worker/main.py", tpl)
        self.assertIn("Restart=on-failure", tpl)

        # Reject newline directive injection
        with self.assertRaises(ValueError):
            systemd.generate_service_template(
                service_name="demo",
                description="ok\nExecStart=/bin/evil",
                exec_start="/usr/bin/true",
            )

        # Reject invalid restart policy
        with self.assertRaises(ValueError):
            systemd.generate_service_template(
                service_name="demo",
                description="ok",
                exec_start="/usr/bin/true",
                restart="invalid-policy",
            )

    def test_format_bytes_handles_uint64_max(self):
        self.assertEqual(format_bytes(0, zero_label="-"), "-")
        self.assertEqual(format_bytes(18446744073709551615, zero_label="-"), "-")
        self.assertEqual(format_bytes(1048576), "1.0 MB")

    def test_get_service_details_normalizes_memory_and_oneshot(self):
        fake_out = "\n".join(
            [
                "Id=backup.service",
                "Description=Daily Backup",
                "LoadState=loaded",
                "ActiveState=active",
                "SubState=exited",
                "UnitFileState=enabled",
                "MainPID=0",
                "MemoryCurrent=18446744073709551615",
                "FragmentPath=/etc/systemd/system/backup.service",
                "User=backupuser",
            ]
        )
        with patch.object(systemd, "_run_systemctl", return_value=(0, fake_out, "", False)):
            details = systemd.get_service_details("backup.service", scope="system")

        self.assertTrue(details["is_running"])
        self.assertTrue(details["is_enabled"])
        self.assertEqual(details["execution_user"], "backupuser")
        self.assertEqual(details["memory_bytes"], 0)
        self.assertEqual(details["memory_formatted"], "-")

    def test_user_scope_uses_user_flag(self):
        with patch.object(systemd, "run_cmd", return_value=(0, "ok", "")) as mock_run:
            ok, _ = systemd.control_service("my-user-app.service", "restart", scope="user")
            self.assertTrue(ok)
            mock_run.assert_called_once_with(
                ["systemctl", "--user", "restart", "--", "my-user-app.service"]
            )

    def test_get_all_managed_services_does_not_mutate_tracked_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tracked_path = Path(tmpdir) / "tracked_services.json"
            tracked_path.write_text("[]", encoding="utf-8")
            with (
                patch.object(systemd, "TRACKED_FILE", tracked_path),
                patch.object(
                    systemd,
                    "scan_custom_system_services",
                    return_value=[{"name": "demo.service", "scope": "system", "category": "System (Custom)"}],
                ),
                patch.object(
                    systemd,
                    "get_service_details",
                    return_value={
                        "name": "demo.service",
                        "is_running": True,
                        "is_failed": False,
                        "is_enabled": True,
                        "scope": "system",
                    },
                ),
            ):
                services = systemd.get_all_managed_services()
                self.assertEqual(len(services), 1)
                self.assertEqual(tracked_path.read_text(encoding="utf-8"), "[]")


class TestFastAPIEndpoints(unittest.TestCase):
    def _asgi_request(self, method: str, path: str, query_string: bytes = b""):
        import asyncio
        from app.main import app

        status_code = 500
        body_chunks = []

        async def _run():
            nonlocal status_code
            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": method,
                "scheme": "http",
                "path": path,
                "raw_path": path.encode("ascii"),
                "query_string": query_string,
                "headers": [(b"host", b"testserver")],
                "client": ("127.0.0.1", 12345),
                "server": ("testserver", 80),
            }

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                nonlocal status_code
                if message["type"] == "http.response.start":
                    status_code = message["status"]
                elif message["type"] == "http.response.body":
                    body_chunks.append(message.get("body", b""))

            await app(scope, receive, send)

        asyncio.run(_run())
        return status_code, b"".join(body_chunks).decode("utf-8")

    def test_routes_health_metrics_and_docker_only_template(self):
        status, body = self._asgi_request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertIn('"status":"ok"', body)

        with patch.dict(os.environ, {"DOCKER_ONLY": "true"}):
            status, body = self._asgi_request("GET", "/")
            self.assertEqual(status, 200)
            self.assertIn("window.DOCKER_ONLY = true;", body)
            self.assertNotIn("section-systemd", body)

        with patch.dict(os.environ, {"DOCKER_ONLY": "false"}):
            status, body = self._asgi_request("GET", "/")
            self.assertEqual(status, 200)
            self.assertIn("window.DOCKER_ONLY = false;", body)
            self.assertIn("section-systemd", body)
            self.assertNotIn("ck21im", body)

        # Validation rejection via HTTP endpoints
        self.assertEqual(self._asgi_request("GET", "/api/services/-bad-flag")[0], 400)
        self.assertEqual(self._asgi_request("GET", "/api/docker/containers/-bad-id")[0], 400)

        # /metrics live-only when daemon down
        with patch("app.core.docker.manager.is_docker_available", return_value=(False, "down", {})):
            status, body = self._asgi_request("GET", "/metrics")
            self.assertEqual(status, 200)
            self.assertIn("docker_daemon_up 0", body)
            self.assertNotIn("jenkins-master", body)


if __name__ == "__main__":
    unittest.main()
