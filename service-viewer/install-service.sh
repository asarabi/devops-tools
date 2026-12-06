#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEMPLATE_FILE="${DIR}/service-viewer.service"
TARGET_FILE="/etc/systemd/system/service-viewer.service"

echo "=================================================="
echo "🚀 Service Viewer systemd 서비스 설치 및 기동"
echo "=================================================="

if [ ! -f "${TEMPLATE_FILE}" ]; then
    echo "❌ ${TEMPLATE_FILE} 파일을 찾을 수 없습니다." >&2
    exit 1
fi

PYTHON_BIN="$(command -v python3)"
if [ -x "${DIR}/venv/bin/python3" ]; then
    PYTHON_BIN="${DIR}/venv/bin/python3"
fi

TMP_UNIT="$(mktemp)"
trap 'rm -f "${TMP_UNIT}"' EXIT

sed \
    -e "s|__WORK_DIR__|${DIR}|g" \
    -e "s|__PYTHON_BIN__|${PYTHON_BIN}|g" \
    "${TEMPLATE_FILE}" > "${TMP_UNIT}"

echo "1. ${TARGET_FILE} 에 유닛 파일 생성 (경로: ${DIR}, Python: ${PYTHON_BIN})..."
sudo install -m 0644 "${TMP_UNIT}" "${TARGET_FILE}"

echo "2. systemd 데몬 리로드..."
sudo systemctl daemon-reload

echo "3. 부팅 시 자동실행 등록 및 즉시 시작..."
sudo systemctl enable --now service-viewer.service

echo ""
echo "✅ 설치 및 기동이 완료되었습니다!"
echo "👉 브라우저 접속: http://localhost:${PORT:-8082}"
echo ""
sudo systemctl status service-viewer.service --no-pager
