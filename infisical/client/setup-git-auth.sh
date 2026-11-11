#!/usr/bin/env bash
# ==============================================================================
# Git 인증 자동화 스크립트 (setup-git-auth.sh)
#
# 역할:
#   1. Infisical CLI(또는 Fallback 로컬 .env)로부터 Gerrit HTTP Password 및
#      GitHub PAT(Personal Access Token) 시크릿을 조회
#   2. ~/.netrc 파일을 엄격한 권한(chmod 600)으로 동적 생성하여
#      이후 모든 git clone/fetch/push 작업이 암호 입력 없이 무인증으로 동작하도록 지원
#   3. Infisical 서버 장애 시 로컬 .env를 Fallback으로 자동 전환하는 예외 처리 내장
#   4. 보안: 콘솔 및 로그에 토큰 평문이 노출되지 않도록 trace(set -x) 강제 차단 및 마스킹
# ==============================================================================
set -euo pipefail

# [보안] 스크립트 전체에서 set -x(트레이스) 강제 비활성화하여 CI/CD 로그 노출 방지
set +x 2>/dev/null || true

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NETRC_FILE="${HOME}/.netrc"

# 색상 정의
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info()  { echo -e "${BLUE}[INFO]${NC} $*"; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC} $*" >&2; }
log_error() { echo -e "${RED}[ERROR]${NC} $*" >&2; }
log_success(){ echo -e "${GREEN}[SUCCESS]${NC} $*"; }

# 1. 설정 기본값 로드
INFISICAL_API_URL="${INFISICAL_API_URL:-http://localhost:8080}"
INFISICAL_PROJECT_ID="${INFISICAL_PROJECT_ID:-}"
INFISICAL_ENV="${INFISICAL_ENV:-prod}"
INFISICAL_CLIENT_ID="${INFISICAL_CLIENT_ID:-}"
INFISICAL_CLIENT_SECRET="${INFISICAL_CLIENT_SECRET:-}"

GERRIT_HOST="${GERRIT_HOST:-gerrit.mycompany.com}"
GERRIT_USERNAME="${GERRIT_USERNAME:-builder-bot}"
GITHUB_HOST="${GITHUB_HOST:-github.com}"
GITHUB_USERNAME="${GITHUB_USERNAME:-git}"

# 시크릿 저장용 내부 변수 (기존 환경변수 계승)
GERRIT_PASSWORD="${GERRIT_PASSWORD:-}"
GITHUB_TOKEN="${GITHUB_TOKEN:-}"
AUTH_SOURCE=""

# 2. Infisical 서버에서 시크릿 조회 시도
fetch_from_infisical() {
    if ! command -v infisical >/dev/null 2>&1; then
        log_warn "infisical CLI가 시스템에 설치되어 있지 않습니다."
        return 1
    fi

    if [ -z "${INFISICAL_CLIENT_ID}" ] || [ -z "${INFISICAL_CLIENT_SECRET}" ]; then
        log_warn "INFISICAL_CLIENT_ID 또는 INFISICAL_CLIENT_SECRET이 지정되지 않았습니다."
        return 1
    fi

    log_info "Infisical 서버(${INFISICAL_API_URL})로부터 Machine Identity 인증 및 시크릿 조회 시도 중..."

    # infisical export 실행 (표준에러는 임시파일로 받아 디버깅 지원하되 시크릿 노출 차단)
    local tmp_err
    tmp_err=$(mktemp)
    local raw_secrets=""

    local cli_args=(
        export
        --domain="${INFISICAL_API_URL}"
        --env="${INFISICAL_ENV}"
        --format=dotenv
    )

    if [ -n "${INFISICAL_PROJECT_ID}" ]; then
        cli_args+=(--projectId="${INFISICAL_PROJECT_ID}")
    fi

    # Machine Identity 환경변수 전달하여 비밀번호 조회 (subshell에서 격리 실행)
    if raw_secrets=$(
        INFISICAL_CLIENT_ID="${INFISICAL_CLIENT_ID}" \
        INFISICAL_CLIENT_SECRET="${INFISICAL_CLIENT_SECRET}" \
        infisical "${cli_args[@]}" 2>"${tmp_err}"
    ); then
        rm -f "${tmp_err}"

        # 반환된 dotenv 스트림 파싱
        while IFS= read -r line || [ -n "$line" ]; do
            # 주석 및 빈 줄 무시
            [[ "$line" =~ ^[[:space:]]*# ]] && continue
            [[ -z "${line// }" ]] && continue

            if [[ "$line" =~ ^GERRIT_PASSWORD=(.*)$ ]]; then
                GERRIT_PASSWORD="${BASH_REMATCH[1]}"
                # 따옴표 제거
                GERRIT_PASSWORD="${GERRIT_PASSWORD%\"}"
                GERRIT_PASSWORD="${GERRIT_PASSWORD#\"}"
                GERRIT_PASSWORD="${GERRIT_PASSWORD%\'}"
                GERRIT_PASSWORD="${GERRIT_PASSWORD#\'}"
            fi
            if [[ "$line" =~ ^GERRIT_USERNAME=(.*)$ ]]; then
                local tmp_u="${BASH_REMATCH[1]}"
                GERRIT_USERNAME="${tmp_u%\"}"; GERRIT_USERNAME="${GERRIT_USERNAME#\"}"
            fi
            if [[ "$line" =~ ^GITHUB_TOKEN=(.*)$ ]]; then
                GITHUB_TOKEN="${BASH_REMATCH[1]}"
                GITHUB_TOKEN="${GITHUB_TOKEN%\"}"
                GITHUB_TOKEN="${GITHUB_TOKEN#\"}"
                GITHUB_TOKEN="${GITHUB_TOKEN%\'}"
                GITHUB_TOKEN="${GITHUB_TOKEN#\'}"
            fi
            if [[ "$line" =~ ^GITHUB_USERNAME=(.*)$ ]]; then
                local tmp_gu="${BASH_REMATCH[1]}"
                GITHUB_USERNAME="${tmp_gu%\"}"; GITHUB_USERNAME="${GITHUB_USERNAME#\"}"
            fi
        done <<< "${raw_secrets}"

        if [ -n "${GERRIT_PASSWORD}" ] || [ -n "${GITHUB_TOKEN}" ]; then
            AUTH_SOURCE="Infisical Server (${INFISICAL_API_URL})"
            return 0
        fi
        log_warn "Infisical 서버에서 GERRIT_PASSWORD 또는 GITHUB_TOKEN을 찾지 못했습니다."
        return 1
    else
        local err_msg
        err_msg=$(head -n 2 "${tmp_err}" 2>/dev/null || echo "Unknown error")
        rm -f "${tmp_err}"
        log_warn "Infisical 시크릿 조회 실패: ${err_msg}"
        return 1
    fi
}

# 3. 로컬 .env Fallback 로직
fetch_from_local_env() {
    log_warn "Infisical 장애 대응: 로컬 .env Fallback 모드로 전환합니다."

    local candidate_files=(
        "${PWD}/.env"
        "${SCRIPT_DIR}/.env"
        "${HOME}/.env.secrets"
        "/etc/secrets/.env"
    )

    local found_file=""
    for f in "${candidate_files[@]}"; do
        if [ -f "$f" ]; then
            found_file="$f"
            break
        fi
    done

    if [ -z "${found_file}" ]; then
        log_error "Fallback 가능한 로컬 .env 파일을 찾을 수 없습니다."
        return 1
    fi

    log_info "로컬 파일(${found_file})로부터 자격 증명을 읽어옵니다..."

    while IFS= read -r line || [ -n "$line" ]; do
        [[ "$line" =~ ^[[:space:]]*# ]] && continue
        [[ -z "${line// }" ]] && continue

        if [[ "$line" =~ ^GERRIT_PASSWORD=(.*)$ ]]; then
            GERRIT_PASSWORD="${BASH_REMATCH[1]}"
            GERRIT_PASSWORD="${GERRIT_PASSWORD%\"}"; GERRIT_PASSWORD="${GERRIT_PASSWORD#\"}"
        fi
        if [[ "$line" =~ ^GERRIT_USERNAME=(.*)$ ]]; then
            GERRIT_USERNAME="${BASH_REMATCH[1]}"
            GERRIT_USERNAME="${GERRIT_USERNAME%\"}"; GERRIT_USERNAME="${GERRIT_USERNAME#\"}"
        fi
        if [[ "$line" =~ ^GITHUB_TOKEN=(.*)$ ]]; then
            GITHUB_TOKEN="${BASH_REMATCH[1]}"
            GITHUB_TOKEN="${GITHUB_TOKEN%\"}"; GITHUB_TOKEN="${GITHUB_TOKEN#\"}"
        fi
        if [[ "$line" =~ ^GITHUB_USERNAME=(.*)$ ]]; then
            GITHUB_USERNAME="${BASH_REMATCH[1]}"
            GITHUB_USERNAME="${GITHUB_USERNAME%\"}"; GITHUB_USERNAME="${GITHUB_USERNAME#\"}"
        fi
    done < "${found_file}"

    if [ -n "${GERRIT_PASSWORD}" ] || [ -n "${GITHUB_TOKEN}" ]; then
        AUTH_SOURCE="Local Fallback (.env: ${found_file})"
        return 0
    fi

    log_error "로컬 ${found_file} 내에 GERRIT_PASSWORD 또는 GITHUB_TOKEN이 정의되어 있지 않습니다."
    return 1
}

# 4. 자격 증명 획득 실행 (환경변수 기설정 -> Infisical 서버 -> 로컬 Fallback)
if [ -n "${GERRIT_PASSWORD:-}" ] || [ -n "${GITHUB_TOKEN:-}" ]; then
    AUTH_SOURCE="Environment Variables (Pre-set)"
elif fetch_from_infisical; then
    :
elif fetch_from_local_env; then
    :
else
    log_error "모든 자격 증명 조회 방법(Infisical 및 Local Fallback)이 실패했습니다."
    exit 1
fi

# 5. ~/.netrc 파일 안전 생성 (Atomic Write & chmod 600)
# 보안을 위해 umask 077 설정하여 생성되는 모든 임시파일이 본인만 읽기 가능하도록 함
TMP_NETRC=$(mktemp "${HOME}/.netrc.tmp.XXXXXX")
chmod 600 "${TMP_NETRC}"

cleanup() {
    rm -f "${TMP_NETRC}"
}
trap cleanup EXIT

# 기존 .netrc 파일이 있는 경우 다른 머신 설정 보존 (Gerrit, GitHub 항목만 갱신)
if [ -f "${NETRC_FILE}" ]; then
    # 기존 파일에서 Gerrit과 GitHub 호스트 블록을 제외하고 복사
    awk -v gerrit="${GERRIT_HOST}" -v github="${GITHUB_HOST}" '
        $1 == "machine" && ($2 == gerrit || $2 == github) { skip = 1; next }
        $1 == "machine" { skip = 0 }
        !skip { print }
    ' "${NETRC_FILE}" > "${TMP_NETRC}" || true
fi

# 신규 인증 정보 블록 추가
cat <<EOF >> "${TMP_NETRC}"

# --- Generated by setup-git-auth.sh (Source: ${AUTH_SOURCE}) ---
EOF

if [ -n "${GERRIT_PASSWORD}" ]; then
    cat <<EOF >> "${TMP_NETRC}"
machine ${GERRIT_HOST}
  login ${GERRIT_USERNAME}
  password ${GERRIT_PASSWORD}
EOF
fi

if [ -n "${GITHUB_TOKEN}" ]; then
    cat <<EOF >> "${TMP_NETRC}"
machine ${GITHUB_HOST}
  login ${GITHUB_USERNAME}
  password ${GITHUB_TOKEN}
EOF
fi

# 원자적(Atomic) 파일 교체 및 최종 권한 600 적용
mv "${TMP_NETRC}" "${NETRC_FILE}"
chmod 600 "${NETRC_FILE}"

log_success "=================================================================="
log_success "  ✓ ~/.netrc 파일이 안전하게 생성되었습니다! (권한: 600)"
log_success "  - 인증 출처: ${AUTH_SOURCE}"
[ -n "${GERRIT_PASSWORD}" ] && log_success "  - Gerrit 호스트: ${GERRIT_HOST} (계정: ${GERRIT_USERNAME})"
[ -n "${GITHUB_TOKEN}" ]     && log_success "  - GitHub 호스트: ${GITHUB_HOST} (계정: ${GITHUB_USERNAME})"
log_success "  - 이제 암호 입력 없이 git clone/fetch/push 작업이 가능합니다."
log_success "=================================================================="
