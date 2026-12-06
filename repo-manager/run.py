"""Entrypoint for Repo Manager web server."""

import os
import uvicorn


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8081"))
    host = os.environ.get("HOST", "0.0.0.0")
    reload_enabled = _env_bool("RELOAD", default=False)

    print(f"\n🚀 Repo Manager 웹 서버 시작: http://{host}:{port}")
    if reload_enabled:
        print("♻️  개발 모드: Auto-Reload 활성화 (RELOAD=true)")
    print("👉 브라우저에서 위 주소로 접속하세요.\n")

    uvicorn.run("app.main:app", host=host, port=port, reload=reload_enabled)
