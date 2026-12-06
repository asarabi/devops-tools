"""systemd custom service discovery, inspection, lifecycle control, and unit file management."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
from typing import Any, Dict, List, Optional, Tuple

from .config import DATA_DIR, SELF_SERVICE_NAMES
from .formatting import MAX_VALID_BYTES, format_bytes as _shared_format_bytes

TRACKED_FILE = DATA_DIR / "tracked_services.json"
SYSTEMD_SYSTEM_DIR = Path("/etc/systemd/system")
SYSTEMD_USER_DIR = Path.home() / ".config" / "systemd" / "user"

SERVICE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9@_.:-]{0,200}$")
ALLOWED_ACTIONS = frozenset({"start", "stop", "restart", "enable", "disable", "reload"})
ALLOWED_RESTART_POLICIES = frozenset(
    {"no", "on-success", "on-failure", "on-abnormal", "on-watchdog", "on-abort", "always"}
)

_tracked_lock = threading.Lock()


def format_bytes(size: int) -> str:
    """Format memory bytes for systemd display (returns '-' for zero/sentinel values)."""
    return _shared_format_bytes(size, zero_label="-")


def normalize_service_name(service_name: str) -> str:
    """Validate and normalize a systemd `.service` unit name against path/flag injection."""
    name = (service_name or "").strip()
    if not name:
        raise ValueError("서비스 이름이 비어 있습니다.")
    if not name.endswith(".service"):
        name = f"{name}.service"
    if not SERVICE_NAME_RE.match(name) or ".." in name or "/" in name or "\\" in name:
        raise ValueError(f"유효하지 않은 systemd 서비스 이름입니다: {service_name!r}")
    return name


def is_self_service(service_name: str, pid: int = 0) -> bool:
    """Return True if the target unit is this Service Viewer daemon itself."""
    if service_name in SELF_SERVICE_NAMES:
        return True
    if pid > 0 and pid in (os.getpid(), os.getppid()):
        return True
    return False


def _sanitize_directive_value(field_name: str, value: str) -> str:
    """Prevent systemd directive injection via embedded CR/LF characters."""
    if "\n" in value or "\r" in value:
        raise ValueError(f"'{field_name}' 필드에 줄바꿈 문자를 포함할 수 없습니다.")
    return value.strip()


def run_cmd(args: List[str], timeout: int = 15) -> Tuple[int, str, str]:
    """Execute a subprocess safely without shell interpolation."""
    try:
        proc = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", f"Command timed out after {timeout}s"
    except FileNotFoundError as e:
        return 127, "", f"명령어를 찾을 수 없습니다: {e.filename or args[0]}"
    except Exception as e:
        return 1, "", str(e)


def _needs_sudo(error_msg: str) -> bool:
    lower = error_msg.lower()
    return (
        "interactive authentication" in lower
        or "access denied" in lower
        or "permission denied" in lower
    )


def _run_systemctl(
    sub_args: List[str],
    scope: str = "system",
    allow_sudo: bool = False,
) -> Tuple[int, str, str, bool]:
    """Run systemctl with optional `--user` scope and non-interactive `sudo -n` fallback."""
    base_cmd = ["systemctl", "--user", *sub_args] if scope == "user" else ["systemctl", *sub_args]
    code, out, err = run_cmd(base_cmd)
    if code == 0 or not allow_sudo or scope == "user":
        return code, out, err, False

    error_msg = err or out
    if _needs_sudo(error_msg):
        s_code, s_out, s_err = run_cmd(["sudo", "-n", "systemctl", *sub_args])
        if s_code == 0:
            return 0, s_out, s_err, True
        return s_code, s_out, s_err or error_msg, False
    return code, out, err, False


def load_tracked_services() -> List[Dict[str, Any]]:
    with _tracked_lock:
        if not TRACKED_FILE.exists():
            return []
        try:
            with open(TRACKED_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            return []


def save_tracked_services(services: List[Dict[str, Any]]) -> None:
    """Atomically persist tracked services metadata to disk."""
    with _tracked_lock:
        TRACKED_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=str(TRACKED_FILE.parent), prefix=".tracked_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(services, f, indent=2, ensure_ascii=False)
            os.replace(tmp_path, TRACKED_FILE)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise


def _resolve_service_scope(service_name: str, explicit_scope: Optional[str] = None) -> str:
    if explicit_scope in ("system", "user"):
        return explicit_scope
    for item in load_tracked_services():
        if item.get("name") == service_name and item.get("scope") in ("system", "user"):
            return item["scope"]
    if (SYSTEMD_SYSTEM_DIR / service_name).exists():
        return "system"
    if (SYSTEMD_USER_DIR / service_name).exists():
        return "user"
    return "system"


def _unit_dir_for_scope(scope: str) -> Path:
    return SYSTEMD_USER_DIR if scope == "user" else SYSTEMD_SYSTEM_DIR


def scan_custom_system_services() -> List[Dict[str, str]]:
    """Scan `/etc/systemd/system` and `~/.config/systemd/user` for custom `.service` unit files."""
    discovered: List[Dict[str, str]] = []

    if SYSTEMD_SYSTEM_DIR.exists():
        for item in SYSTEMD_SYSTEM_DIR.glob("*.service"):
            if not item.is_symlink():
                discovered.append({"name": item.name, "scope": "system", "category": "System (Custom)"})
            else:
                try:
                    target = str(item.resolve())
                except (OSError, RuntimeError):
                    continue
                if not target.startswith("/lib/systemd") and not target.startswith("/usr/lib/systemd"):
                    discovered.append({"name": item.name, "scope": "system", "category": "System (Custom)"})

    if SYSTEMD_USER_DIR.exists():
        for item in SYSTEMD_USER_DIR.glob("*.service"):
            discovered.append({"name": item.name, "scope": "user", "category": "User Service"})

    return discovered


def get_service_details(service_name: str, scope: Optional[str] = None) -> Dict[str, Any]:
    """Retrieve live properties of a systemd unit."""
    name = normalize_service_name(service_name)
    resolved_scope = _resolve_service_scope(name, scope)

    props_to_fetch = [
        "Id",
        "Description",
        "LoadState",
        "ActiveState",
        "SubState",
        "UnitFileState",
        "MainPID",
        "MemoryCurrent",
        "ActiveEnterTimestamp",
        "ExecMainStartTimestamp",
        "FragmentPath",
        "User",
    ]
    code, out, _, _ = _run_systemctl(
        ["show", f"--property={','.join(props_to_fetch)}", "--", name],
        scope=resolved_scope,
    )

    props: Dict[str, str] = {}
    if code == 0:
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                props[k.strip()] = v.strip()

    active_state = props.get("ActiveState", "unknown")
    sub_state = props.get("SubState", "unknown")
    unit_file_state = props.get("UnitFileState", "unknown")
    load_state = props.get("LoadState", "not-found")

    pid_str = props.get("MainPID", "0")
    pid = int(pid_str) if pid_str.isdigit() else 0

    mem_str = props.get("MemoryCurrent", "0")
    raw_mem = int(mem_str) if mem_str.isdigit() else 0
    mem_bytes = raw_mem if 0 < raw_mem <= MAX_VALID_BYTES else 0

    unit_dir = _unit_dir_for_scope(resolved_scope)
    unit_path = props.get("FragmentPath", "")
    if not unit_path and (unit_dir / name).exists():
        unit_path = str(unit_dir / name)

    exec_user = props.get("User", "")
    if not exec_user or exec_user == "[not set]":
        exec_user = os.environ.get("USER", "user") if resolved_scope == "user" else "root"

    return {
        "name": name,
        "scope": resolved_scope,
        "description": props.get("Description", ""),
        "load_state": load_state,
        "active_state": active_state,
        "sub_state": sub_state,
        "unit_file_state": unit_file_state,
        "pid": pid,
        "execution_user": exec_user,
        "is_self": is_self_service(name, pid),
        "memory_formatted": format_bytes(mem_bytes),
        "memory_bytes": mem_bytes,
        "active_since": props.get("ActiveEnterTimestamp", ""),
        "unit_path": unit_path,
        "is_running": active_state == "active" and sub_state in ("running", "exited"),
        "is_failed": active_state == "failed" or sub_state == "failed",
        "is_enabled": unit_file_state == "enabled",
    }


def get_all_managed_services() -> List[Dict[str, Any]]:
    """Return tracked services merged in-memory with auto-discovered custom units (no GET write side-effect)."""
    tracked: Dict[str, Dict[str, Any]] = {s["name"]: dict(s) for s in load_tracked_services() if s.get("name")}
    for item in scan_custom_system_services():
        unit_name = item["name"]
        if unit_name not in tracked:
            tracked[unit_name] = {
                "name": unit_name,
                "description": "",
                "category": item.get("category", "Custom"),
                "scope": item.get("scope", "system"),
            }

    result: List[Dict[str, Any]] = []
    for s_meta in tracked.values():
        try:
            details = get_service_details(s_meta["name"], scope=s_meta.get("scope"))
        except ValueError:
            continue
        result.append({**s_meta, **details})

    result.sort(key=lambda x: (0 if x.get("is_running") else 1, x["name"]))
    return result


def control_service(service_name: str, action: str, scope: Optional[str] = None) -> Tuple[bool, str]:
    """Run start/stop/restart/enable/disable/reload on a service with self-protection."""
    try:
        name = normalize_service_name(service_name)
    except ValueError as e:
        return False, str(e)

    action = (action or "").strip().lower()
    if action not in ALLOWED_ACTIONS:
        return False, f"Invalid action '{action}'. Allowed: {', '.join(sorted(ALLOWED_ACTIONS))}"

    if is_self_service(name) and action in ("stop", "disable"):
        return (
            False,
            "자체 보호: Service Viewer 대시보드 자기 자신은 웹 화면에서 중지하거나 비활성화할 수 없습니다. (터미널에서 직접 제어하세요)",
        )

    resolved_scope = _resolve_service_scope(name, scope)
    code, out, err, used_sudo = _run_systemctl([action, "--", name], scope=resolved_scope, allow_sudo=True)
    if code != 0:
        error_msg = err or out or f"Failed with exit code {code}"
        if _needs_sudo(error_msg):
            return False, f"권한 부족: 'sudo' 실행 또는 passwordless sudoers 설정이 필요합니다. ({error_msg})"
        return False, error_msg

    suffix = " via sudo" if used_sudo else ""
    return True, f"Service {name} {action}ed successfully{suffix}"


def get_service_logs(service_name: str, lines: int = 100, scope: Optional[str] = None) -> str:
    """Fetch recent `journalctl` logs for a service."""
    try:
        name = normalize_service_name(service_name)
    except ValueError as e:
        return str(e)

    resolved_scope = _resolve_service_scope(name, scope)
    cmd = ["journalctl"]
    if resolved_scope == "user":
        cmd.append("--user")
    cmd.extend(["-u", name, "-n", str(int(lines)), "--no-pager"])

    code, out, err = run_cmd(cmd)
    if code == 0:
        return out if out else "(No log entries found for this service)"
    return f"Error reading logs: {err or out}"


def read_unit_content(service_name: str, scope: Optional[str] = None) -> Tuple[bool, str]:
    """Read `.service` unit file content safely."""
    try:
        name = normalize_service_name(service_name)
    except ValueError as e:
        return False, str(e)

    resolved_scope = _resolve_service_scope(name, scope)
    unit_file = _unit_dir_for_scope(resolved_scope) / name
    if unit_file.exists():
        try:
            return True, unit_file.read_text(encoding="utf-8")
        except PermissionError:
            if resolved_scope == "system":
                code, out, _ = run_cmd(["sudo", "-n", "cat", "--", str(unit_file)])
                if code == 0:
                    return True, out
            return False, f"Permission denied reading {unit_file}"
        except OSError as e:
            return False, str(e)

    code, out, _, _ = _run_systemctl(["cat", "--", name], scope=resolved_scope)
    if code == 0 and out:
        return True, out
    return False, f"Unit file for {name} not found."


def write_unit_file(
    service_name: str,
    content: str,
    enable_now: bool = False,
    category: str = "Custom",
    scope: Optional[str] = None,
) -> Tuple[bool, str]:
    """Write a systemd unit file safely, reload daemon, and optionally enable/start it."""
    try:
        name = normalize_service_name(service_name)
    except ValueError as e:
        return False, str(e)

    if is_self_service(name):
        return (
            False,
            "자체 보호: Service Viewer 자기 자신의 유닛 파일은 웹 화면에서 수정할 수 없습니다.",
        )

    resolved_scope = _resolve_service_scope(name, scope)
    unit_dir = _unit_dir_for_scope(resolved_scope)
    unit_file = unit_dir / name

    try:
        if resolved_scope == "user":
            unit_dir.mkdir(parents=True, exist_ok=True)
        unit_file.write_text(content, encoding="utf-8")
    except PermissionError:
        if resolved_scope == "user":
            return False, f"유저 유닛 파일 저장 권한이 없습니다: {unit_file}"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=str(DATA_DIR), prefix=".unit_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(content)
            code, _, err = run_cmd(["sudo", "-n", "install", "-m", "644", "-o", "root", "-g", "root", tmp_path, str(unit_file)])
            if code != 0:
                return False, f"파일 저장 실패 (권한 필요): {err or 'sudo 권한이 필요합니다'}"
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
    except OSError as e:
        return False, f"유닛 파일 저장 오류: {e}"

    reload_code, _, reload_err, _ = _run_systemctl(["daemon-reload"], scope=resolved_scope, allow_sudo=True)
    if reload_code != 0:
        return False, f"유닛 파일은 저장되었으나 daemon-reload 실패: {reload_err}"

    tracked = load_tracked_services()
    if not any(s.get("name") == name for s in tracked):
        tracked.append(
            {
                "name": name,
                "description": "",
                "category": category,
                "scope": resolved_scope,
                "tracked_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        save_tracked_services(tracked)

    if enable_now:
        ok_en, msg_en = control_service(name, "enable", scope=resolved_scope)
        ok_st, msg_st = control_service(name, "start", scope=resolved_scope)
        if not ok_en or not ok_st:
            return False, f"유닛 저장 완료, 하지만 활성화/시작 중 오류 발생: {msg_en}; {msg_st}"

    return True, f"Service unit {name} created/updated successfully."


def delete_service_unit(service_name: str, scope: Optional[str] = None) -> Tuple[bool, str]:
    """Stop, disable, delete unit file, reload daemon, and un-track service (with self-protection)."""
    try:
        name = normalize_service_name(service_name)
    except ValueError as e:
        return False, str(e)

    if is_self_service(name):
        return (
            False,
            "자체 보호: Service Viewer 대시보드 자기 자신은 웹 화면에서 삭제할 수 없습니다.",
        )

    resolved_scope = _resolve_service_scope(name, scope)
    control_service(name, "stop", scope=resolved_scope)
    control_service(name, "disable", scope=resolved_scope)

    unit_file = _unit_dir_for_scope(resolved_scope) / name
    if unit_file.exists():
        try:
            unit_file.unlink()
        except PermissionError:
            if resolved_scope == "user":
                return False, f"파일 삭제 권한이 없습니다: {unit_file}"
            code, _, err = run_cmd(["sudo", "-n", "rm", "-f", "--", str(unit_file)])
            if code != 0:
                return False, f"파일 삭제 실패: {err}"
        except OSError as e:
            return False, f"파일 삭제 오류: {e}"

    _run_systemctl(["daemon-reload"], scope=resolved_scope, allow_sudo=True)

    tracked = [s for s in load_tracked_services() if s.get("name") != name]
    save_tracked_services(tracked)
    return True, f"Service {name} deleted successfully."


def generate_service_template(
    service_name: str,
    description: str,
    exec_start: str,
    working_dir: str = "",
    user: str = "",
    restart: str = "always",
    env_vars: Optional[List[str]] = None,
) -> str:
    """Generate a validated systemd `.service` unit template."""
    name = normalize_service_name(service_name)
    clean_desc = _sanitize_directive_value("description", description or name)
    clean_exec = _sanitize_directive_value("exec_start", exec_start)
    if not clean_exec:
        raise ValueError("exec_start 값은 필수입니다.")

    clean_restart = _sanitize_directive_value("restart", restart or "always")
    if clean_restart not in ALLOWED_RESTART_POLICIES:
        raise ValueError(f"허용되지 않은 Restart 정책입니다: {clean_restart!r}")

    lines = [
        "[Unit]",
        f"Description={clean_desc}",
        "After=network.target",
        "",
        "[Service]",
        "Type=simple",
    ]
    if user and user.strip():
        lines.append(f"User={_sanitize_directive_value('user', user)}")
    if working_dir and working_dir.strip():
        lines.append(f"WorkingDirectory={_sanitize_directive_value('working_dir', working_dir)}")

    for env in env_vars or []:
        if env and env.strip():
            lines.append(f"Environment={_sanitize_directive_value('environment', env)}")

    lines.extend(
        [
            f"ExecStart={clean_exec}",
            f"Restart={clean_restart}",
            "RestartSec=3",
            "",
            "[Install]",
            "WantedBy=multi-user.target",
            "",
        ]
    )
    return "\n".join(lines)
