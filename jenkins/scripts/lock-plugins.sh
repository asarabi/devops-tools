#!/usr/bin/env bash
# ==============================================================================
# Jenkins Plugin Version Lock Extractor (scripts/lock-plugins.sh)
#
# 빌드된 Jenkins 이미지에서 의존성이 해결된 전체 플러그인(name:version) 목록을
# 안전하게 추출하여 plugins.txt로 저장합니다.
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JENKINS_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
IMAGE_NAME="${1:-devops-tools/jenkins:2.541.3-lts-jdk17}"
OUT_FILE="${2:-${JENKINS_DIR}/plugins.txt}"

if ! command -v docker >/dev/null 2>&1; then
    echo "[ERROR] docker 명령어를 찾을 수 없습니다." >&2
    exit 1
fi

TMP_OUT="$(mktemp)"
trap 'rm -f "${TMP_OUT}"' EXIT

docker run --rm --entrypoint bash "${IMAGE_NAME}" -c '
set -euo pipefail
for jpi in /usr/share/jenkins/ref/plugins/*.jpi; do
    [ -f "${jpi}" ] || continue
    name="$(basename "${jpi}" .jpi)"
    ver="$(unzip -p "${jpi}" META-INF/MANIFEST.MF | awk -F": " "/^Plugin-Version:/ {gsub(/\r/, \"\", \$2); print \$2; exit}")"
    printf "%s:%s\n" "${name}" "${ver}"
done
' | LC_ALL=C sort > "${TMP_OUT}"

COUNT="$(wc -l < "${TMP_OUT}")"
mv "${TMP_OUT}" "${OUT_FILE}"
echo "[OK] ${COUNT}개 플러그인 버전을 ${OUT_FILE}에 고정했습니다."
