#!/usr/bin/env bash
# ==============================================================================
# Infisical Client Shared Shell Library (lib/common.sh)
#
# 제공 기능:
#   - 표준 로깅 함수 (stdout 오염 방지를 위해 모든 로그를 stderr로 출력)
#   - 안전한 .env 파서 (source 실행 금지 — 명령어 인젝션 차단, CRLF/export/따옴표 지원)
#   - Infisical CLI 2단계 Universal Auth 로그인 헬퍼
# ==============================================================================

# [보안] 호출 측에서 set -x가 켜져 있더라도 트레이스 강제 차단
set +x 2>/dev/null || true

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

LOG_PREFIX="${LOG_PREFIX:-INFISICAL}"

log_info()    { echo -e "${BLUE}[${LOG_PREFIX}]${NC} $*" >&2; }
log_warn()    { echo -e "${YELLOW}[${LOG_PREFIX}:WARN]${NC} $*" >&2; }
log_error()   { echo -e "${RED}[${LOG_PREFIX}:ERROR]${NC} $*" >&2; }
log_success() { echo -e "${GREEN}[${LOG_PREFIX}:OK]${NC} $*" >&2; }

# 따옴표 쌍이 일치하는 경우에만 외부 따옴표 제거 + CRLF 정리
strip_dotenv_value() {
    local val="$1"
    # 끝쪽 CR(\r) 및 공백 제거
    val="${val%$'\r'}"
    val="${val#"${val%%[![:space:]]*}"}"
    val="${val%"${val##*[![:space:]]}"}"

    if [[ "${#val}" -ge 2 ]]; then
        if [[ "${val:0:1}" == '"' && "${val: -1}" == '"' ]]; then
            val="${val:1:${#val}-2}"
        elif [[ "${val:0:1}" == "'" && "${val: -1}" == "'" ]]; then
            val="${val:1:${#val}-2}"
        fi
    fi
    printf '%s' "${val}"
}

# 단일 dotenv 라인을 파싱하여 PARSED_KEY, PARSED_VAL에 설정 (성공 0 / 무시 1)
parse_dotenv_line() {
    local line="$1"
    PARSED_KEY=""
    PARSED_VAL=""

    # 끝쪽 CR 제거 및 앞뒤 공백 트리밍
    line="${line%$'\r'}"
    line="${line#"${line%%[![:space:]]*}"}"

    # 빈 줄 또는 주석 무시
    [[ -z "${line}" || "${line:0:1}" == "#" ]] && return 1

    # 선택적 `export ` 접두사 허용
    if [[ "${line}" =~ ^export[[:space:]]+(.+)$ ]]; then
        line="${BASH_REMATCH[1]}"
    fi

    # 유효한 식별자 KEY=VALUE 형식만 허용
    if [[ "${line}" =~ ^([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=(.*)$ ]]; then
        PARSED_KEY="${BASH_REMATCH[1]}"
        PARSED_VAL="$(strip_dotenv_value "${BASH_REMATCH[2]}")"
        return 0
    fi
    return 1
}

# 안전한 .env 파일 로드 (source 미사용 — 임의 셸 명령 실행 원천 차단)
# 인자:
#   $1: 파일 경로
#   $2: 허용 키 정규식 (선택, 비어 있으면 모든 유효 KEY=VALUE 로드)
#   $3: overwrite 여부 ("true"면 기존 환경변수 덮어쓰기, 기본값 "false")
load_dotenv_file_safe() {
    local file_path="$1"
    local key_filter="${2:-}"
    local overwrite="${3:-false}"
    local loaded_count=0

    [ -f "${file_path}" ] || return 1

    local line=""
    while IFS= read -r line || [ -n "${line}" ]; do
        if parse_dotenv_line "${line}"; then
            if [ -n "${key_filter}" ] && [[ ! "${PARSED_KEY}" =~ ${key_filter} ]]; then
                continue
            fi
            if [ "${overwrite}" = "true" ] || [ -z "${!PARSED_KEY:-}" ]; then
                export "${PARSED_KEY}=${PARSED_VAL}"
                loaded_count=$((loaded_count + 1))
            fi
        fi
    done < "${file_path}"

    [ "${loaded_count}" -gt 0 ]
}

# 공통 Fallback .env 후보 경로 목록 반환 (줄바꿈 구분)
get_fallback_env_candidates() {
    local script_dir="$1"
    printf '%s\n' \
        "${PWD}/.env" \
        "${script_dir}/.env" \
        "${HOME}/.env.secrets" \
        "/etc/secrets/.env"
}

# Infisical CLI 2단계 Universal Auth 로그인
# 성공 시 짧은 수명의 액세스 토큰을 stdout으로 출력, 실패 시 비정상 종료
infisical_universal_auth_login() {
    local domain="$1"
    local client_id="$2"
    local client_secret="$3"
    local err_file="$4"

    if [ -n "${INFISICAL_TOKEN:-}" ]; then
        printf '%s' "${INFISICAL_TOKEN}"
        return 0
    fi

    if ! command -v infisical >/dev/null 2>&1; then
        printf 'infisical CLI not installed\n' > "${err_file}"
        return 1
    fi

    if [ -z "${client_id}" ] || [ -z "${client_secret}" ]; then
        printf 'INFISICAL_CLIENT_ID or INFISICAL_CLIENT_SECRET is empty\n' > "${err_file}"
        return 1
    fi

    local token=""
    if token=$(
        infisical login \
            --method=universal-auth \
            --domain="${domain}" \
            --client-id="${client_id}" \
            --client-secret="${client_secret}" \
            --plain \
            --silent 2>"${err_file}"
    ); then
        token="${token%$'\r'}"
        token="${token%$'\n'}"
        if [ -n "${token}" ]; then
            printf '%s' "${token}"
            return 0
        fi
    fi

    return 1
}
