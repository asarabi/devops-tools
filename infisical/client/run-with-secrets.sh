#!/usr/bin/env bash
# ==============================================================================
# 무디스크(Zero-Disk) 시크릿 주입 실행 래퍼 (run-with-secrets.sh)
#
# 역할:
#   1. Infisical CLI 2단계 Universal Auth 로그인(infisical login -> INFISICAL_TOKEN)으로
#      실행 전 인증 가능 여부를 확인하고, 성공 시 `infisical run -- <cmd>`로 프로세스
#      메모리에만 시크릿을 주입 (디스크에 .env 파일 생성 없음)
#   2. Infisical CLI 미설치, 자격증명 미설정, 또는 서버 장애/로그인 실패 시
#      로컬 Fallback .env 파일을 안전한 키-값 파서(source 미사용)로 로드하여 실행 지속
#   3. 보안: set +x 강제 차단, 모든 래퍼 로그를 stderr로 분리하여 명령 stdout 보존
#
# 사용법:
#   ./run-with-secrets.sh python3 sync_worker.py
#   ./run-with-secrets.sh pytest tests/
# ==============================================================================
set -euo pipefail
set +x 2>/dev/null || true

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_PREFIX="SECRET-RUN"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

if [ $# -eq 0 ]; then
    log_error "실행할 명령어를 지정해야 합니다."
    echo "사용법: $0 <command> [args...]" >&2
    echo "예시:   $0 python3 script.py" >&2
    exit 1
fi

TMP_ERR="$(mktemp)"
cleanup_tmp() {
    rm -f "${TMP_ERR}" 2>/dev/null || true
}
trap cleanup_tmp EXIT

# 1. client/.env에서 INFISICAL_* 연결 메타데이터 로드 (기존 환경변수 우선)
if [ -f "${SCRIPT_DIR}/.env" ]; then
    load_dotenv_file_safe \
        "${SCRIPT_DIR}/.env" \
        '^INFISICAL_(API_URL|PROJECT_ID|ENV|CLIENT_ID|CLIENT_SECRET|TOKEN)$' \
        "false" || true
fi

INFISICAL_API_URL="${INFISICAL_API_URL:-http://localhost:8080}"
INFISICAL_PROJECT_ID="${INFISICAL_PROJECT_ID:-}"
INFISICAL_ENV="${INFISICAL_ENV:-prod}"
INFISICAL_CLIENT_ID="${INFISICAL_CLIENT_ID:-}"
INFISICAL_CLIENT_SECRET="${INFISICAL_CLIENT_SECRET:-}"

# 2. Infisical 2단계 Universal Auth 로그인 시도 (실패 시 exec 전에 Fallback으로 안전 전환)
TOKEN=""
if TOKEN="$(infisical_universal_auth_login "${INFISICAL_API_URL}" "${INFISICAL_CLIENT_ID}" "${INFISICAL_CLIENT_SECRET}" "${TMP_ERR}")"; then
    if [ -z "${INFISICAL_PROJECT_ID}" ] && [ ! -f "${PWD}/.infisical.json" ]; then
        log_warn "INFISICAL_PROJECT_ID가 설정되지 않았고 .infisical.json도 없어 Fallback으로 전환합니다."
    else
        cli_args=(
            run
            --domain="${INFISICAL_API_URL}"
            --env="${INFISICAL_ENV}"
        )
        if [ -n "${INFISICAL_PROJECT_ID}" ]; then
            cli_args+=(--projectId="${INFISICAL_PROJECT_ID}")
        fi

        log_info "Infisical(${INFISICAL_API_URL}, env=${INFISICAL_ENV})에서 시크릿을 메모리로 주입하여 실행합니다: $*"
        rm -f "${TMP_ERR}" 2>/dev/null || true
        trap - EXIT
        export INFISICAL_TOKEN="${TOKEN}"
        exec infisical "${cli_args[@]}" -- "$@"
    fi
else
    err_msg="$(head -n 2 "${TMP_ERR}" 2>/dev/null || echo "auth/connection failed")"
    log_warn "Infisical 인증/연결 불가 (${err_msg}) — 로컬 Fallback 모드로 전환합니다."
fi

# 3. 로컬 Fallback 모드: 안전한 파서로 후보 .env 파일들에서 미설정 변수 로드 (source 금지!)
LOADED_ANY=false
while IFS= read -r candidate; do
    [ -f "${candidate}" ] || continue
    if load_dotenv_file_safe "${candidate}" "" "false"; then
        log_info "로컬 Fallback 파일 로드 완료: ${candidate}"
        LOADED_ANY=true
    fi
done < <(get_fallback_env_candidates "${SCRIPT_DIR}")

if [ "${LOADED_ANY}" = "false" ]; then
    log_warn "추가로 로드된 로컬 .env 파일이 없습니다. 현재 프로세스 환경변수로 실행합니다."
fi

rm -f "${TMP_ERR}" 2>/dev/null || true
trap - EXIT
exec "$@"
