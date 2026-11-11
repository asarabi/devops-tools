#!/usr/bin/env bash
# ==============================================================================
# 런타임 시크릿 주입 래퍼 스크립트 (run-with-secrets.sh)
#
# 역할:
#   1. 기존 'python script.py' 또는 임의의 빌드/배포 명령어 실행을 래핑
#   2. Infisical Machine Identity(Client ID/Secret)를 통해 중앙 서버로부터
#      최신 시크릿을 실시간으로 가져와 대상 프로세스의 메모리에 직접 주입 (Zero-Disk)
#   3. Infisical CLI 미설치 또는 네트워크 장애 시 로컬 .env Fallback 실행
#   4. 보안: 실행 중 환경변수 값 평문 출력 차단 (set +x 보장)
#
# 사용법:
#   ./run-with-secrets.sh <실행할 명령어 및 인자>
#   예) ./run-with-secrets.sh python3 main.py
#   예) ./run-with-secrets.sh pytest tests/
#   예) ./run-with-secrets.sh bash ./deploy.sh
# ==============================================================================
set -euo pipefail

# [보안] 셸 트레이스 강제 비활성화
set +x 2>/dev/null || true

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 인자 확인
if [ $# -eq 0 ]; then
    echo "사용법: $0 <명령어> [인자...]" >&2
    echo "예시:   $0 python3 sync_repos.py" >&2
    exit 1
fi

# 색상 정의
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info()  { echo -e "${BLUE}[INFISICAL-RUN]${NC} $*" >&2; }
log_warn()  { echo -e "${YELLOW}[INFISICAL-RUN:WARN]${NC} $*" >&2; }
log_error() { echo -e "${RED}[INFISICAL-RUN:ERROR]${NC} $*" >&2; }

# 1. 클라이언트 설정 로드 (환경변수가 없을 경우 client/.env 파일 참조)
if [ -f "${SCRIPT_DIR}/.env" ]; then
    # 필요 설정 변수만 안전하게 추출 (주석 제외)
    while IFS= read -r line || [ -n "$line" ]; do
        [[ "$line" =~ ^[[:space:]]*# ]] && continue
        [[ -z "${line// }" ]] && continue
        if [[ "$line" =~ ^(INFISICAL_API_URL|INFISICAL_PROJECT_ID|INFISICAL_ENV|INFISICAL_CLIENT_ID|INFISICAL_CLIENT_SECRET)=(.*)$ ]]; then
            key="${BASH_REMATCH[1]}"
            val="${BASH_REMATCH[2]}"
            val="${val%\"}"; val="${val#\"}"; val="${val%\'}"; val="${val#\'}"
            if [ -z "${!key:-}" ]; then
                export "${key}=${val}"
            fi
        fi
    done < "${SCRIPT_DIR}/.env"
fi

INFISICAL_API_URL="${INFISICAL_API_URL:-http://localhost:8080}"
INFISICAL_PROJECT_ID="${INFISICAL_PROJECT_ID:-}"
INFISICAL_ENV="${INFISICAL_ENV:-prod}"
INFISICAL_CLIENT_ID="${INFISICAL_CLIENT_ID:-}"
INFISICAL_CLIENT_SECRET="${INFISICAL_CLIENT_SECRET:-}"

# 2. Infisical CLI 실행 가능 여부 판단
USE_INFISICAL=false
if command -v infisical >/dev/null 2>&1; then
    if [ -n "${INFISICAL_CLIENT_ID}" ] && [ -n "${INFISICAL_CLIENT_SECRET}" ]; then
        USE_INFISICAL=true
    fi
fi

# 3. Infisical을 통한 런타임 주입 실행
if [ "${USE_INFISICAL}" = "true" ]; then
    log_info "Infisical 서버(${INFISICAL_API_URL})로부터 시크릿을 주입하여 프로세스를 시작합니다."

    cli_args=(
        run
        --domain="${INFISICAL_API_URL}"
        --env="${INFISICAL_ENV}"
        --clientId="${INFISICAL_CLIENT_ID}"
        --clientSecret="${INFISICAL_CLIENT_SECRET}"
    )

    if [ -n "${INFISICAL_PROJECT_ID}" ]; then
        cli_args+=(--projectId="${INFISICAL_PROJECT_ID}")
    fi

    cli_args+=(-- "$@")

    # exec를 사용하여 PID를 교체, 시크릿이 메모리에만 존재하도록 함
    exec infisical "${cli_args[@]}"
fi

# 4. Fallback: 로컬 .env 파일을 로드하여 직접 실행
log_warn "Infisical CLI 또는 Machine Identity 자격 증명이 없어 로컬 .env Fallback 모드로 실행합니다."

candidate_env_files=(
    "${PWD}/.env"
    "${SCRIPT_DIR}/.env"
    "${HOME}/.env.secrets"
)

loaded_env=false
for f in "${candidate_env_files[@]}"; do
    if [ -f "$f" ]; then
        log_info "로컬 환경변수 파일 로드: $f"
        # export all variables from file safely
        set -a
        # shellcheck disable=SC1090
        source "$f"
        set +a
        loaded_env=true
        break
    fi
done

if [ "${loaded_env}" = "false" ]; then
    log_warn "로컬 .env 파일을 찾지 못했습니다. 현재 쉘 환경변수 상태 그대로 명령어를 실행합니다."
fi

# 대상 프로세스 직접 실행
exec "$@"

