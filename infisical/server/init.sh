#!/usr/bin/env bash
# ==============================================================================
# Infisical Self-Hosted Initialization Script (init.sh)
#
# 역할:
#   1. 프로덕션 수준의 암호화 키(ENCRYPTION_KEY, AUTH_SECRET, DB_PASSWORD)를 무작위 생성
#   2. server/.env 설정 파일 생성 및 보안 권한(chmod 600) 부여
#   3. Docker 환경 검증 및 서비스 기동 옵션 제공
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/.env"
ENV_EXAMPLE="${SCRIPT_DIR}/.env.example"

# 색상 정의
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${BLUE}================================================================${NC}"
echo -e "${BLUE}  🚀 Infisical Self-Hosted Server 초기화 및 설정 시작  ${NC}"
echo -e "${BLUE}================================================================${NC}"

# 1. 필수 도구 확인 (openssl, docker)
command -v openssl >/dev/null 2>&1 || {
    echo -e "${RED}[오류] openssl이 설치되어 있지 않습니다. 설치 후 다시 시도하십시오.${NC}" >&2
    exit 1
}

DOCKER_CMD=""
if command -v docker >/dev/null 2>&1; then
    if docker compose version >/dev/null 2>&1; then
        DOCKER_CMD="docker compose"
    elif command -v docker-compose >/dev/null 2>&1; then
        DOCKER_CMD="docker-compose"
    fi
fi

# 2. .env 파일 존재 여부 확인
if [ -f "${ENV_FILE}" ]; then
    echo -e "${YELLOW}[주의] 이미 ${ENV_FILE} 파일이 존재합니다.${NC}"
    read -r -p "기존 설정을 덮어쓰고 키를 재생성하시겠습니까? (y/N): " CONFIRM
    if [[ ! "${CONFIRM}" =~ ^[Yy]$ ]]; then
        echo -e "${GREEN}[정보] 기존 .env 설정을 유지합니다.${NC}"
    else
        echo -e "${YELLOW}[정보] 기존 .env를 백업 후 재생성합니다.${NC}"
        cp "${ENV_FILE}" "${ENV_FILE}.bak.$(date +%Y%m%d%H%M%S)"
        GENERATE_NEW=true
    fi
else
    GENERATE_NEW=true
fi

# 3. 신규 키 생성 및 .env 작성
if [ "${GENERATE_NEW:-false}" = "true" ]; then
    echo -e "${BLUE}[1/3] 암호화 키 및 데이터베이스 비밀번호 생성 중...${NC}"

    # 16-byte hex (32 글자) - Infisical 프로젝트 암호화 키
    ENCRYPTION_KEY=$(openssl rand -hex 16)
    # JWT 인증 토큰 서명용 키
    AUTH_SECRET=$(openssl rand -base64 32)
    # Postgres DB 비밀번호
    DB_PASSWORD=$(openssl rand -hex 16)
    DB_USER="infisical"
    DB_NAME="infisical"
    INFISICAL_PORT="8080"
    SITE_URL="http://localhost:${INFISICAL_PORT}"

    echo -e "${BLUE}[2/3] .env 파일 생성 중 (${ENV_FILE})...${NC}"
    cat <<EOF > "${ENV_FILE}"
# ==============================================================================
# Infisical Self-Hosted Environment Variables (Generated: $(date -u +"%Y-%m-%dT%H:%M:%SZ"))
# ==============================================================================

# 보안 암호화 키
ENCRYPTION_KEY=${ENCRYPTION_KEY}
AUTH_SECRET=${AUTH_SECRET}

# 서비스 접속 주소
SITE_URL=${SITE_URL}
INFISICAL_PORT=${INFISICAL_PORT}

# PostgreSQL Database
DB_USER=${DB_USER}
DB_PASSWORD=${DB_PASSWORD}
DB_NAME=${DB_NAME}
DB_HOST=db
DB_PORT=5432
DB_CONNECTION_URI=postgresql://${DB_USER}:${DB_PASSWORD}@db:5432/${DB_NAME}

# Redis
REDIS_HOST=redis
REDIS_PORT=6379
REDIS_URL=redis://redis:6379

# 시스템 운영 파라미터
NODE_ENV=production
TELEMETRY_ENABLED=false
SIGN_UP_ALLOWED=true
INVITE_ONLY_SIGNUP=false
EOF

    # 보안을 위해 파일 권한 600 설정 (소유자만 읽기/쓰기 가능)
    chmod 600 "${ENV_FILE}"
    echo -e "${GREEN}✓ .env 파일이 안전하게 생성되었습니다 (권한: 600).${NC}"
fi

# 4. 서비스 기동 여부 확인
echo -e "${BLUE}[3/3] Docker 환경 점검...${NC}"
if [ -z "${DOCKER_CMD}" ]; then
    echo -e "${YELLOW}[경고] docker compose 명령어를 찾을 수 없습니다.${NC}"
    echo -e "Docker 설치 후 아래 명령어로 직접 기동하십시오:"
    echo -e "  cd ${SCRIPT_DIR} && docker compose up -d"
else
    echo -e "${GREEN}✓ Docker Compose 지원 확인 (${DOCKER_CMD})${NC}"
    read -r -p "지금 Infisical 서버 컨테이너를 기동하시겠습니까? (Y/n): " START_NOW
    START_NOW=${START_NOW:-Y}
    if [[ "${START_NOW}" =~ ^[Yy]$ ]]; then
        echo -e "${BLUE}컨테이너 빌드 및 백그라운드 기동 실행 중...${NC}"
        cd "${SCRIPT_DIR}"
        ${DOCKER_CMD} up -d
        echo ""
        echo -e "${GREEN}================================================================${NC}"
        echo -e "${GREEN}  ✓ Infisical 서버 기동 명령이 완료되었습니다!${NC}"
        echo -e "${GREEN}================================================================${NC}"
        echo -e "  - 웹 대시보드 접속: ${BLUE}http://localhost:8080${NC}"
        echo -e "  - 상태 확인:        ${YELLOW}cd ${SCRIPT_DIR} && ${DOCKER_CMD} ps${NC}"
        echo -e "  - 로그 모니터링:    ${YELLOW}cd ${SCRIPT_DIR} && ${DOCKER_CMD} logs -f${NC}"
        echo -e "  - 다음 단계:        브라우저 접속 후 최초 관리자(Admin) 계정을 생성하십시오."
        echo ""
        exit 0
    fi
fi

echo -e "${GREEN}설정이 완료되었습니다. 언제든지 'cd ${SCRIPT_DIR} && docker compose up -d' 로 기동 가능합니다.${NC}"

