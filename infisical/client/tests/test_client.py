"""Unit and integration tests for Infisical client tools (Python SDK wrapper & Bash scripts)."""

import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

CLIENT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CLIENT_DIR))

from secret_manager import SecretManager, _parse_dotenv_file, mask_secret_for_display  # noqa: E402


class TestSecretManager(unittest.TestCase):
    def setUp(self):
        SecretManager.reset_instance()

    def tearDown(self):
        SecretManager.reset_instance()

    def test_mask_secret_never_reveals_short_secrets(self):
        self.assertEqual(mask_secret_for_display(None), "(not found)")
        self.assertEqual(mask_secret_for_display("abcd"), "****")
        self.assertEqual(mask_secret_for_display("1234567"), "****")
        self.assertEqual(mask_secret_for_display("12345678"), "12****78")

    def test_dotenv_parser_handles_export_quotes_and_comments(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env_file = Path(tmpdir) / ".env"
            env_file.write_text(
                "# comment\n"
                "export FOO='bar baz'\n"
                'DOUBLE="quoted"\n'
                "MISMATCH=\"keep'\n"
                "EMPTY=\n",
                encoding="utf-8",
            )
            parsed = _parse_dotenv_file(env_file)
        self.assertEqual(parsed["FOO"], "bar baz")
        self.assertEqual(parsed["DOUBLE"], "quoted")
        self.assertEqual(parsed["MISMATCH"], "\"keep'")
        self.assertEqual(parsed["EMPTY"], "")

    def test_dotenv_loaded_before_reading_infisical_credentials(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env_file = Path(tmpdir) / ".env"
            env_file.write_text(
                "INFISICAL_API_URL=http://from-dotenv:8080\n"
                "INFISICAL_PROJECT_ID=proj-from-dotenv\n"
                "APP_SECRET=local-val\n",
                encoding="utf-8",
            )
            clean_env = {k: v for k, v in os.environ.items() if not k.startswith("INFISICAL_") and k != "APP_SECRET"}
            with patch.dict(os.environ, clean_env, clear=True):
                sm = SecretManager(fallback_dotenv_paths=[env_file])
                self.assertEqual(sm.site_url, "http://from-dotenv:8080")
                self.assertEqual(sm.project_id, "proj-from-dotenv")
                self.assertEqual(sm.get_secret("APP_SECRET"), "local-val")
                # get_all_secrets fallback excludes INFISICAL_* metadata and PATH
                all_sec = sm.get_all_secrets()
                self.assertEqual(all_sec, {"APP_SECRET": "local-val"})

    def test_per_path_cache_isolation_and_empty_string_value(self):
        sm = SecretManager(fallback_dotenv_paths=[])
        sm.sdk_available = True
        sm._sdk_flavor = "infisical_sdk"
        sm.project_id = "proj-1"

        mock_client = MagicMock()

        def fake_get(secret_name, project_id, environment_slug, secret_path):
            if secret_path == "/a":
                return SimpleNamespace(secretValue="val-a")
            if secret_path == "/empty":
                return SimpleNamespace(secretValue="")
            return SimpleNamespace(secretValue="val-b")

        mock_client.secrets.get_secret_by_name.side_effect = fake_get
        sm.client = mock_client

        self.assertEqual(sm.get_secret("KEY", secret_path="/a"), "val-a")
        self.assertEqual(sm.get_secret("KEY", secret_path="/b"), "val-b")
        # Empty string secret must NOT fall back to default
        self.assertEqual(sm.get_secret("KEY", default="fallback", secret_path="/empty"), "")
        # Cached hit does not re-query SDK
        self.assertEqual(sm.get_secret("KEY", secret_path="/a"), "val-a")
        self.assertEqual(mock_client.secrets.get_secret_by_name.call_count, 3)

        sm.clear_cache()
        self.assertEqual(sm.get_secret("KEY", secret_path="/a"), "val-a")
        self.assertEqual(mock_client.secrets.get_secret_by_name.call_count, 4)


class TestClientShellScripts(unittest.TestCase):
    def test_setup_git_auth_preserves_default_stanza_and_supports_cleanup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            netrc = home / ".netrc"
            netrc.write_text(
                "machine existing.example.com\n  login keepme\n  password keeppw\n\ndefault\n  login anon\n",
                encoding="utf-8",
            )
            env_file = home / ".env"
            env_file.write_text(
                "GERRIT_HOST=gerrit.corp.local\n"
                "GERRIT_USERNAME=bot\n"
                "GERRIT_PASSWORD='gerrit-secret'\r\n",
                encoding="utf-8",
            )

            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(home),
                "NETRC_FILE": str(netrc),
                # Simulate GitHub Actions where GITHUB_TOKEN is already set, while GERRIT_PASSWORD comes from fallback
                "GITHUB_TOKEN": "ghp_preset_token",
                "GITHUB_HOST": "github.com",
                "GITHUB_USERNAME": "ci-bot",
            }
            res = subprocess.run(
                ["bash", str(CLIENT_DIR / "setup-git-auth.sh")],
                cwd=str(home),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            mode = stat.S_IMODE(netrc.stat().st_mode)
            self.assertEqual(mode, 0o600)

            content = netrc.read_text(encoding="utf-8")
            self.assertIn("machine existing.example.com", content)
            self.assertIn("default\n  login anon", content)
            self.assertIn("machine gerrit.corp.local", content)
            self.assertIn("password gerrit-secret", content)
            self.assertIn("password ghp_preset_token", content)
            self.assertNotIn("\r", content)

            # Idempotent second run does not duplicate markers
            res2 = subprocess.run(
                ["bash", str(CLIENT_DIR / "setup-git-auth.sh")],
                cwd=str(home),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res2.returncode, 0, msg=res2.stderr)
            self.assertEqual(netrc.read_text(encoding="utf-8").count("# BEGIN setup-git-auth.sh"), 1)

            # --cleanup removes only managed block, keeping existing & default stanzas
            res_clean = subprocess.run(
                ["bash", str(CLIENT_DIR / "setup-git-auth.sh"), "--cleanup"],
                cwd=str(home),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_clean.returncode, 0, msg=res_clean.stderr)
            after_clean = netrc.read_text(encoding="utf-8")
            self.assertIn("machine existing.example.com", after_clean)
            self.assertIn("default\n  login anon", after_clean)
            self.assertNotIn("gerrit-secret", after_clean)
            self.assertNotIn("ghp_preset_token", after_clean)

    def test_run_with_secrets_safe_fallback_never_executes_dotenv_code(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            work = Path(tmpdir)
            pwn_marker = work / "pwned"
            (work / ".env").write_text(
                f"export SAFE_KEY='hello world'\r\n"
                f"INJECT_TEST=$(touch {pwn_marker})\n"
                f"PRESET_KEY=from-dotenv\n",
                encoding="utf-8",
            )
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(work),
                "PRESET_KEY": "from-env",
            }
            res = subprocess.run(
                [
                    "bash",
                    str(CLIENT_DIR / "run-with-secrets.sh"),
                    "python3",
                    "-c",
                    "import os; print(os.environ.get('SAFE_KEY'), '|', os.environ.get('PRESET_KEY'))",
                ],
                cwd=str(work),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            # stdout must only contain wrapped command output (wrapper logs go to stderr)
            self.assertEqual(res.stdout.strip(), "hello world | from-env")
            # Shell command substitution inside .env must NOT have executed
            self.assertFalse(pwn_marker.exists())


if __name__ == "__main__":
    unittest.main()
