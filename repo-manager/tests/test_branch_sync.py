"""Unit and ASGI endpoint tests for Repo Manager (branch sync, config, history, verifier, jenkins)."""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import load_config  # noqa: E402
from app.repositories.history import HistoryRepository, validate_execution_id  # noqa: E402
from app.services.jenkins import (  # noqa: E402
    filter_executable_items,
    format_target_list,
    trigger_jenkins_build,
    validate_job_name,
)
from app.services.parser import parse_raw_text  # noqa: E402
from app.services.verifier import evaluate_batch, evaluate_mock  # noqa: E402


class TestConfigPrecedence(unittest.TestCase):
    def test_env_vars_override_yaml_and_handle_empty_sections(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_file = Path(tmpdir) / "config.yaml"
            cfg_file.write_text(
                "jenkins:\n"
                "  url: http://yaml-jenkins:9090\n"
                "  job_name: yaml-job\n"
                "repo_scope:\n",  # None value!
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"JENKINS_URL": "http://env-jenkins:9090", "REPO_SCOPE_URL": "http://env-scope:8000"},
                clear=False,
            ):
                cfg = load_config(cfg_file)

        self.assertEqual(cfg["jenkins"]["url"], "http://env-jenkins:9090")
        self.assertEqual(cfg["jenkins"]["job_name"], "yaml-job")
        self.assertEqual(cfg["repo_scope"]["url"], "http://env-scope:8000")

    def test_malformed_yaml_falls_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_file = Path(tmpdir) / "bad.yaml"
            bad_file.write_text(":::invalid: [yaml", encoding="utf-8")
            cfg = load_config(bad_file)
        self.assertEqual(cfg["jenkins"]["job_name"], "repo-sync-pipeline")


class TestParserAndVerifier(unittest.TestCase):
    def test_parse_raw_text_skips_comments_and_flags_bad_lines(self):
        raw = "# comment\n\na/repo main b/repo dev\nbad-line-only-two-tokens foo\n"
        items = parse_raw_text(raw)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["status"], "PENDING")
        self.assertEqual(items[0]["line_num"], 3)
        self.assertEqual(items[1]["status"], "ERROR")
        self.assertEqual(items[1]["action"], "BLOCKED")

    def test_evaluate_mock_statuses(self):
        ready = evaluate_mock(
            {"from_repo": "a/r", "from_branch": "dev", "to_repo": "b/r", "to_branch": "feat/x", "status": "PENDING"}
        )
        warn = evaluate_mock(
            {"from_repo": "a/r", "from_branch": "dev", "to_repo": "b/r", "to_branch": "main", "status": "PENDING"}
        )
        err = evaluate_mock(
            {"from_repo": "invalid/r", "from_branch": "dev", "to_repo": "b/r", "to_branch": "dev", "status": "PENDING"}
        )
        self.assertEqual(ready["status"], "READY")
        self.assertEqual(warn["status"], "WARNING")
        self.assertEqual(err["status"], "ERROR")

    def test_repo_scope_failure_does_not_silently_fallback_to_mock(self):
        fake_client = MagicMock()
        fake_client.post = AsyncMock(side_effect=ConnectionError("connection refused"))
        items = parse_raw_text("a/repo dev b/repo feat/new")
        results = asyncio.run(
            evaluate_batch(items, repo_scope_url="http://repo-scope:8000", http_client=fake_client)
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "ERROR")
        self.assertEqual(results[0]["action"], "VERIFICATION_FAILED")


class TestHistoryAndJenkinsSafety(unittest.TestCase):
    def test_execution_id_validation_blocks_path_traversal(self):
        self.assertEqual(validate_execution_id("exec-1700000000000-a1b2c3"), "exec-1700000000000-a1b2c3")
        for bad in ("../secret", "exec-123/../../etc", "arbitrary", "exec-123;rm"):
            with self.assertRaises(ValueError):
                validate_execution_id(bad)

    def test_history_repository_atomic_save_load_delete_and_monotonic_build_num(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo = HistoryRepository(Path(tmpdir))
            eid1 = repo.generate_execution_id()
            eid2 = repo.generate_execution_id()
            self.assertNotEqual(eid1, eid2)

            b1 = repo.next_simulated_build_number()
            repo.save({"id": eid1, "build_number": b1, "status": "SIMULATED", "job_name": "sync"})
            b2 = repo.next_simulated_build_number()
            self.assertEqual(b2, b1 + 1)
            repo.save({"id": eid2, "build_number": b2, "status": "SIMULATED", "job_name": "sync"})

            self.assertEqual(repo.count(), 2)
            self.assertEqual(repo.load(eid1)["build_number"], b1)
            self.assertTrue(repo.delete(eid1))
            self.assertEqual(repo.count(), 1)
            # Deleting older record does not reuse build_number b2
            self.assertEqual(repo.next_simulated_build_number(), b2 + 1)

    def test_job_name_validation_and_item_filtering(self):
        self.assertEqual(validate_job_name("repo-sync_v1.2"), "repo-sync_v1.2")
        for bad in ("../admin", "a/b", "-flag", ""):
            with self.assertRaises(ValueError):
                validate_job_name(bad)

        items = [
            {"from_repo": "a", "from_branch": "b", "to_repo": "c", "to_branch": "d", "status": "READY"},
            {"from_repo": "a", "from_branch": "b", "to_repo": "c", "to_branch": "main", "status": "WARNING", "action": "OVERWRITE"},
            {"from_repo": "bad", "from_branch": "", "to_repo": "", "to_branch": "", "status": "ERROR", "action": "BLOCKED"},
        ]
        # Default: only READY
        self.assertEqual(len(filter_executable_items(items, skip_errors=True, allow_overwrite=False)), 1)
        # Allow overwrite: READY + WARNING
        self.assertEqual(len(filter_executable_items(items, skip_errors=True, allow_overwrite=True)), 2)
        # Even with skip_errors=False, syntax/BLOCKED errors are never sent
        self.assertEqual(len(filter_executable_items(items, skip_errors=False, allow_overwrite=False)), 1)
        self.assertEqual(format_target_list(items[:1]), "a b c d")

    def test_jenkins_non_2xx_reports_failed_not_simulated(self):
        fake_resp = MagicMock(status_code=403)
        fake_client = MagicMock()
        fake_client.post = AsyncMock(return_value=fake_resp)

        res = asyncio.run(
            trigger_jenkins_build(
                jenkins_url="http://jenkins.internal:9090",
                job_name="repo-sync-pipeline",
                username="admin",
                api_token="real-token",
                execution_id="exec-1-abcdef",
                target_list="a b c d",
                simulated_build_number=101,
                http_client=fake_client,
            )
        )
        self.assertEqual(res.status, "FAILED")
        self.assertIn("403", res.note)


class TestBranchSyncFastAPIEndpoints(unittest.TestCase):
    def _asgi_request(self, method: str, path: str, json_body=None):
        from fastapi import FastAPI
        from app.api.branch_sync import router as branch_sync_router

        app = FastAPI()
        app.include_router(branch_sync_router)

        payload = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
        headers = [(b"host", b"testserver")]
        if json_body is not None:
            headers.append((b"content-type", b"application/json"))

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
                "query_string": b"",
                "headers": headers,
                "client": ("127.0.0.1", 12345),
                "server": ("testserver", 80),
            }
            sent = False

            async def receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": payload, "more_body": False}
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                nonlocal status_code
                if message["type"] == "http.response.start":
                    status_code = message["status"]
                elif message["type"] == "http.response.body":
                    body_chunks.append(message.get("body", b""))

            await app(scope, receive, send)

        asyncio.run(_run())
        raw_out = b"".join(body_chunks).decode("utf-8")
        return status_code, json.loads(raw_out) if raw_out else {}

    def test_dry_run_execute_history_and_delete_flow(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_repo = HistoryRepository(Path(tmpdir))
            with patch("app.api.branch_sync.default_history_repo", tmp_repo):
                with patch.dict(os.environ, {"REPO_SCOPE_URL": "", "JENKINS_TOKEN": ""}, clear=False):
                    status, dry = self._asgi_request(
                        "POST",
                        "/api/dry-run",
                        {"raw_text": "svc/a main svc/b feat/1\nsvc/a main svc/b main\nbadline"},
                    )
                    self.assertEqual(status, 200)
                    self.assertEqual(dry["summary"], {"ready": 1, "warning": 1, "error": 1})

                    status, exec_rec = self._asgi_request(
                        "POST",
                        "/api/execute",
                        {
                            "raw_text": "svc/a main svc/b feat/1",
                            "items": dry["results"],
                            "options": {"skip_errors": True, "allow_overwrite": False},
                        },
                    )
                    self.assertEqual(status, 200)
                    self.assertEqual(exec_rec["executed_items"], 1)
                    self.assertEqual(exec_rec["status"], "SIMULATED")

                    eid = exec_rec["id"]
                    status, hist = self._asgi_request("GET", "/api/history")
                    self.assertEqual(status, 200)
                    self.assertEqual(hist["total"], 1)

                    status, detail = self._asgi_request("GET", f"/api/history/{eid}")
                    self.assertEqual(status, 200)
                    self.assertEqual(detail["id"], eid)

                    # Path traversal returns 400
                    status, _ = self._asgi_request("GET", "/api/history/not-a-valid-id")
                    self.assertEqual(status, 400)

                    status, deleted = self._asgi_request("DELETE", f"/api/history/{eid}")
                    self.assertEqual(status, 200)
                    self.assertEqual(deleted["deleted"], eid)

    def test_dashboard_template_renders_under_starlette_1x(self):
        from fastapi.templating import Jinja2Templates
        from starlette.requests import Request

        templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "app" / "templates"))
        req = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
        resp = templates.TemplateResponse(request=req, name="index.html", context={})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Repo Manager", resp.body.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
