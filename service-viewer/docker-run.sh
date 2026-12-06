#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${DIR}"

echo "=================================================="
echo "🐳 Service Viewer (Docker 컨테이너 모드) 실행"
echo "=================================================="

if ! command -v docker >/dev/null 2>&1; then
    echo "❌ Docker 명령어를 찾을 수 없습니다. Docker 설치 여부를 확인하세요." >&2
    exit 1
fi

if docker compose version >/dev/null 2>&1; then
    docker compose up -d --build
elif command -v docker-compose >/dev/null 2>&1; then
    docker-compose up -d --build
else
    echo "❌ docker compose 또는 docker-compose 명령어를 찾을 수 없습니다." >&2
    exit 1
fi

PORT_DISPLAY="${PORT:-8082}"
echo ""
echo "✅ Service Viewer가 Docker 컨테이너(DOCKER_ONLY 모드)로 기동되었습니다!"
echo "👉 대시보드: http://localhost:${PORT_DISPLAY}"
echo "👉 메트릭:   http://localhost:${PORT_DISPLAY}/metrics"
echo "=================================================="
