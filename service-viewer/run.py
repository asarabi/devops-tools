"""Entrypoint for Service Viewer web dashboard."""

import os
import pwd
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
PY_VER = f"python{sys.version_info.major}.{sys.version_info.minor}"

# Prefer local virtualenv site-packages if present
venv_site = PROJECT_DIR / "venv" / "lib" / PY_VER / "site-packages"
if venv_site.exists():
    venv_str = str(venv_site)
    if venv_str not in sys.path:
        sys.path.insert(0, venv_str)

# Inherit invoking user's --user site-packages when launched via sudo
sudo_user = os.environ.get("SUDO_USER")
if sudo_user:
    try:
        user_site = Path(pwd.getpwnam(sudo_user).pw_dir) / ".local" / "lib" / PY_VER / "site-packages"
        if user_site.exists() and str(user_site) not in sys.path:
            sys.path.insert(0, str(user_site))
    except KeyError:
        pass

import uvicorn  # noqa: E402

from app.core.config import (  # noqa: E402
    get_current_user,
    get_host,
    get_port,
    is_docker_only,
    is_reload_enabled,
)

if __name__ == "__main__":
    host = get_host()
    port = get_port()
    reload_enabled = is_reload_enabled()
    docker_only = is_docker_only()
    is_root = os.geteuid() == 0
    current_user = get_current_user()

    print("\n==================================================")
    print(f"🚀 Service Viewer 시작: http://{host}:{port}")
    if docker_only:
        print("🐳 실행 모드: DOCKER_ONLY (컨테이너 전용 대시보드)")
    elif is_root:
        print("🔒 실행 권한: ROOT (systemd 제어 및 Unit 파일 수정 가능)")
    else:
        print(f"👤 실행 권한: USER ({current_user}) - 상태/로그 조회 가능")
        print("   (시스템 서비스 제어 시 sudo 실행 또는 passwordless sudoers 필요)")
    if reload_enabled:
        print("♻️  개발 모드: Uvicorn auto-reload 활성")
    print("==================================================\n")

    uvicorn.run("app.main:app", host=host, port=port, reload=reload_enabled)
