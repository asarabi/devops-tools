#!/bin/bash
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

echo "=================================================="
echo "🐳 Service Viewer (Docker 컨테이너 모드) 실행"
echo "=================================================="

if command -v docker &> /dev/null; then
    if docker compose version &> /dev/null; then
        docker compose up -d --build
    else
        docker-compose up -d --build
    fi
    echo ""
    echo "✅ Service Viewer가 Docker 컨테이너로 성공적으로 기동되었습니다!"
    echo "👉 대시보드: http://localhost:8082"
    echo "👉 메트릭:   http://localhost:8082/metrics"
    echo "=================================================="
else
    echo "❌ Docker 명령어를 찾을 수 없습니다. Docker가 설치되어 있는지 확인하세요."
    exit 1
fi
