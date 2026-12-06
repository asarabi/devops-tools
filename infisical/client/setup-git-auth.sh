#!/usr/bin/env bash
# ==============================================================================
# Git 인증 자동화 스크립트 (setup-git-auth.sh)
#
# 역할:
#   1. Infisical CLI(Universal Auth 2단계 로그인 + export) 또는 로컬 .env Fallback으로
#      Gerrit HTTP Password 및 GitHub PAT 시크릿 조회
#   2. ~/.netrc 파일의 관리 블록(# BEGIN/END setup-git-auth.sh)만 원자적으로 갱신 (chmod 600)
#   3. --cleanup 옵션으로 CI/CD 빌드 종료 후 ~/.netrc에서 관리 블록만 안전하게 제거
#   4. 보안: set +x, umask 077, 개행/공백 인젝션 검증 적용
#
# 사용법:
#   ./setup-git-auth.sh            # 자격 증명 조회 및 ~/.netrc 갱신
#   ./setup-git-auth.sh --cleanup  # ~/.netrc에서 관리 블록만 제거
# ==============================================================================
set -euo pipefail
set +x 2>/dev/null || true
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_PREFIX="GIT-AUTH"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

NETRC_FILE="${NETRC_FILE:-${HOME}/.netrc}"
MARKER_BEGIN="# BEGIN setup-git-auth.sh (managed)"
MARKER_END="# END setup-git-auth.sh (managed)"

TMP_FILES=()
cleanup_temp_files() {
    local f
    for f in "${TMP_FILES[@]:-}"; do
        [ -n "${f}" ] && rm -f "${f}" 2>/dev/null || true
    done
}
trap cleanup_temp_files EXIT

make_temp_file() {
    local template="${1:-/tmp/infisical-git-auth.XXXXXX}"
    local created
    created="$(mktemp "${template}")"
    chmod 600 "${created}"
    TMP_FILES+=("${created}")
    printf '%s' "${created}"
}

# ~/.netrc에서 관리 마커 블록만 제거하여 dst에 기록
strip_managed_netrc_block() {
    local src="$1"
    local dst="$2"
    if [ ! -f "${src}" ]; then
        : > "${dst}"
        return 0
    fi
    awk -v begin="${MARKER_BEGIN}" -v end="${MARKER_END}" '
        $0 == begin { in_block = 1; next }
        $0 == end   { in_block = 0; next }
        !in_block   { print }
    ' "${src}" > "${dst}"
}

# --cleanup 모드: 공용 빌드 에이전트(Jenkins post.always 등)에서 자격 증명 정리
if [ "${1:-}" = "--cleanup" ]; then
    if [ ! -f "${NETRC_FILE}" ]; then
        log_info "${NETRC_FILE} 파일이 존재하지 않아 정리할 항목이 없습니다."
        exit 0
    fi
    tmp_clean="$(make_temp_file "${NETRC_FILE}.tmp.XXXXXX")"
    strip_managed_netrc_block "${NETRC_FILE}" "${tmp_clean}"
    if [ ! -s "${tmp_clean}" ]; then
        rm -f "${NETRC_FILE}"
        log_success "${NETRC_FILE}의 관리 자격 증명을 제거하고 빈 파일을 삭제했습니다."
    else
        mv "${tmp_clean}" "${NETRC_FILE}"
        chmod 600 "${NETRC_FILE}"
        log_success "${NETRC_FILE}에서 관리 블록만 안전하게 제거했습니다 (기존 항목 보존)."
    fi
    exit 0
fi

# .netrc 토큰 안전성 검증 (개행/탭/공백 포함 시 netrc 구문 인젝션 차단)
validate_netrc_token() {
    local field_name="$1"
    local val="$2"
    if [[ "${val}" =~ [[:space:]] ]]; then
        log_error "${field_name} 값에 공백 또는 개행 문자가 포함되어 .netrc에 기록할 수 없습니다."
        return 1
    fi
    return 0
}

# 1. client/.env에서 비시크릿 설정(INFISICAL_*, GERRIT_HOST/USER, GITHUB_HOST/USER) 사전 로드
if [ -f "${SCRIPT_DIR}/.env" ]; then
    load_dotenv_file_safe \
        "${SCRIPT_DIR}/.env" \
        '^(INFISICAL_(API_URL|PROJECT_ID|ENV|CLIENT_ID|CLIENT_SECRET|TOKEN)|GERRIT_(HOST|USERNAME)|GITHUB_(HOST|USERNAME))$' \
        "false" || true
fi

INFISICAL_API_URL="${INFISICAL_API_URL:-http://localhost:8080}"
INFISICAL_PROJECT_ID="${INFISICAL_PROJECT_ID:-}"
INFISICAL_ENV="${INFISICAL_ENV:-prod}"
INFISICAL_CLIENT_ID="${INFISICAL_CLIENT_ID:-}"
INFISICAL_CLIENT_SECRET="${INFISICAL_CLIENT_SECRET:-}"

GERRIT_HOST="${GERRIT_HOST:-gerrit.mycompany.com}"
GERRIT_USERNAME="${GERRIT_USERNAME:-builder-bot}"
GITHUB_HOST="${GITHUB_HOST:-github.com}"
GITHUB_USERNAME="${GITHUB_USERNAME:-git}"

GERRIT_PASSWORD="${GERRIT_PASSWORD:-}"
GITHUB_TOKEN="${GITHUB_TOKEN:-}"
AUTH_SOURCES=()

# dotenv 스트림 또는 파일에서 아직 비어 있는 Git 관련 값만 안전하게 채우기
apply_git_vars_from_dotenv_text() {
    local content="$1"
    local line=""
    while IFS= read -r line || [ -n "${line}" ]; do
        if parse_dotenv_line "${line}"; then
            case "${PARSED_KEY}" in
                GERRIT_PASSWORD) [ -z "${GERRIT_PASSWORD}" ] && GERRIT_PASSWORD="${PARSED_VAL}" ;;
                GERRIT_USERNAME) GERRIT_USERNAME="${PARSED_VAL}" ;;
                GERRIT_HOST)     GERRIT_HOST="${PARSED_VAL}" ;;
                GITHUB_TOKEN)    [ -z "${GITHUB_TOKEN}" ] && GITHUB_TOKEN="${PARSED_VAL}" ;;
                GITHUB_USERNAME) GITHUB_USERNAME="${PARSED_VAL}" ;;
                GITHUB_HOST)     GITHUB_HOST="${PARSED_VAL}" ;;
            esac
        fi
    done <<< "${content}"
}

# 2. Infisical 서버에서 시크릿 조회 (2단계 Universal Auth 로그인 -> export)
fetch_from_infisical() {
    local tmp_err
    tmp_err="$(make_temp_file)"

    local token=""
    if ! token="$(infisical_universal_auth_login "${INFISICAL_API_URL}" "${INFISICAL_CLIENT_ID}" "${INFISICAL_CLIENT_SECRET}" "${tmp_err}")"; then
        local err_msg
        err_msg="$(head -n 2 "${tmp_err}" 2>/dev/null || echo "authentication failed")"
        log_warn "Infisical 인증 실패: ${err_msg}"
        return 1
    fi

    log_info "Infisical 서버(${INFISICAL_API_URL})에서 시크릿 조회 중..."

    local cli_args=(
        export
        --domain="${INFISICAL_API_URL}"
        --env="${INFISICAL_ENV}"
        --format=dotenv
    )
    if [ -n "${INFISICAL_PROJECT_ID}" ]; then
        cli_args+=(--projectId="${INFISICAL_PROJECT_ID}")
    fi

    local raw_secrets=""
    if raw_secrets="$(INFISICAL_TOKEN="${token}" infisical "${cli_args[@]}" 2>"${tmp_err}")"; then
        apply_git_vars_from_dotenv_text "${raw_secrets}"
        if [ -n "${GERRIT_PASSWORD}" ] || [ -n "${GITHUB_TOKEN}" ]; then
            AUTH_SOURCES+=("Infisical (${INFISICAL_API_URL})")
            return 0
        fi
        log_warn "Infisical 응답에서 GERRIT_PASSWORD 또는 GITHUB_TOKEN을 찾지 못했습니다."
        return 1
    fi

    local err_msg
    err_msg="$(head -n 2 "${tmp_err}" 2>/dev/null || echo "export failed")"
    log_warn "Infisical 시크릿 조회 실패: ${err_msg}"
    return 1
}

# 3. 로컬 .env Fallback 조회 (안전 파서 사용)
fetch_from_local_env() {
    log_warn "Infisical 장애/미설정 대응: 로컬 .env Fallback 모드로 전환합니다."

    local candidate=""
    while IFS= read -r candidate; do
        [ -f "${candidate}" ] || continue
        local before_g="${GERRIT_PASSWORD}"
        local before_gh="${GITHUB_TOKEN}"
        apply_git_vars_from_dotenv_text "$(cat "${candidate}")"
        if [ "${GERRIT_PASSWORD}" != "${before_g}" ] || [ "${GITHUB_TOKEN}" != "${before_gh}" ]; then
            AUTH_SOURCES+=("Local Fallback (${candidate})")
            return 0
        fi
    done < <(get_fallback_env_candidates "${SCRIPT_DIR}")

    log_error "Fallback 후보 파일에서 GERRIT_PASSWORD 또는 GITHUB_TOKEN을 찾지 못했습니다."
    return 1
}

# 4. 자격 증명 획득 (환경변수에 둘 다 이미 있으면 원격 생략, 하나라도 비어 있으면 보충 시도)
if [ -n "${GERRIT_PASSWORD}" ] && [ -n "${GITHUB_TOKEN}" ]; then
    AUTH_SOURCES+=("Environment Variables")
else
    if [ -n "${GERRIT_PASSWORD}" ] || [ -n "${GITHUB_TOKEN}" ]; then
        AUTH_SOURCES+=("Environment Variables")
    fi
    if ! fetch_from_infisical; then
        fetch_from_local_env || true
    fi
fi

if [ -z "${GERRIT_PASSWORD}" ] && [ -z "${GITHUB_TOKEN}" ]; then
    log_error "GERRIT_PASSWORD 및 GITHUB_TOKEN을 모두 획득하지 못했습니다."
    exit 1
fi

# 5. 값 안전성 검증
if [ -n "${GERRIT_PASSWORD}" ]; then
    validate_netrc_token "GERRIT_HOST" "${GERRIT_HOST}"
    validate_netrc_token "GERRIT_USERNAME" "${GERRIT_USERNAME}"
    validate_netrc_token "GERRIT_PASSWORD" "${GERRIT_PASSWORD}"
fi
if [ -n "${GITHUB_TOKEN}" ]; then
    validate_netrc_token "GITHUB_HOST" "${GITHUB_HOST}"
    validate_netrc_token "GITHUB_USERNAME" "${GITHUB_USERNAME}"
    validate_netrc_token "GITHUB_TOKEN" "${GITHUB_TOKEN}"
fi

# 6. ~/.netrc 원자적 갱신 (마커 블록 교체 + chmod 600)
mkdir -p "$(dirname "${NETRC_FILE}")"
TMP_NETRC="$(make_temp_file "${NETRC_FILE}.tmp.XXXXXX")"
strip_managed_netrc_block "${NETRC_FILE}" "${TMP_NETRC}"

# 기존 파일 마지막에 빈 줄 보장
if [ -s "${TMP_NETRC}" ]; then
    printf '\n' >> "${TMP_NETRC}"
fi

AUTH_SOURCE_SUMMARY="$(IFS=', '; echo "${AUTH_SOURCES[*]}")"
{
    printf '%s\n' "${MARKER_BEGIN}"
    printf '# Source: %s\n' "${AUTH_SOURCE_SUMMARY}"
    if [ -n "${GERRIT_PASSWORD}" ]; then
        printf 'machine %s\n  login %s\n  password %s\n' \
            "${GERRIT_HOST}" "${GERRIT_USERNAME}" "${GERRIT_PASSWORD}"
    fi
    if [ -n "${GITHUB_TOKEN}" ]; then
        printf 'machine %s\n  login %s\n  password %s\n' \
            "${GITHUB_HOST}" "${GITHUB_USERNAME}" "${GITHUB_TOKEN}"
    fi
    printf '%s\n' "${MARKER_END}"
} >> "${TMP_NETRC}"

mv "${TMP_NETRC}" "${NETRC_FILE}"
chmod 600 "${NETRC_FILE}"

log_success "=================================================================="
log_success "  ✓ ${NETRC_FILE} 파일이 안전하게 갱신되었습니다! (권한: 600)"
log_success "  - 인증 출처: ${AUTH_SOURCE_SUMMARY}"
[ -n "${GERRIT_PASSWORD}" ] && log_success "  - Gerrit 호스트: ${GERRIT_HOST} (계정: ${GERRIT_USERNAME})"
[ -n "${GITHUB_TOKEN}" ]     && log_success "  - GitHub 호스트: ${GITHUB_HOST} (계정: ${GITHUB_USERNAME})"
log_success "  - 정리 명령어: ${BASH_SOURCE[0]} --cleanup"
log_success "=================================================================="
