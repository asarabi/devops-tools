#!/usr/bin/env bash
# ==============================================================================
# Infisical Self-Hosted Initialization Script (init.sh)
#
# 역할:
#   1. 프로덕션 수준의 암호화 키(ENCRYPTION_KEY, AUTH_SECRET, DB_PASSWORD)를 무작위 생성
#   2. server/.env 설정 파일을 umask 077 환경에서 안전하게 생성 (권한 600 보장)
#   3. Docker Compose 환경 점검 및 선택적 서비스 기동
# ==============================================================================
set -euo pipefail
set +x 2>/dev/null || true

# [보안] 생성되는 모든 설정/백업 파일이 처음부터 600 권한을 갖도록 보장
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/.env"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${BLUE}================================================================${NC}"
echo -e "${BLUE}  🚀 Infisical Self-Hosted Server 초기화 및 설정 시작  ${NC}"
echo -e "${BLUE}================================================================${NC}"

# 1. 필수 도구 확인
if ! command -v openssl >/dev/null 2>&1; then
    echo -e "${RED}[오류] openssl이 설치되어 있지 않습니다. 설치 후 다시 시도하십시오.${NC}" >&2
    exit 1
fi

DOCKER_CMD=()
if command -v docker >/dev/null 2>&1; then
    if docker compose version >/dev/null 2>&1; then
        DOCKER_CMD=(docker compose)
    elif command -v docker-compose >/dev/null 2>&1; then
        DOCKER_CMD=(docker-compose)
    fi
fi

# 2. 기존 .env 존재 여부 확인 및 데이터 손실 경고
GENERATE_NEW=false
if [ -f "${ENV_FILE}" ]; then
    echo -e "${YELLOW}[주의] 이미 ${ENV_FILE} 파일이 존재합니다.${NC}"
    echo -e "${RED}[경고] 기존 postgres_data 볼륨이 있는 상태에서 ENCRYPTION_KEY 또는 DB_PASSWORD를 재생성하면"
    echo -e "       DB 접속이 실패하고 기존에 저장된 모든 시크릿을 복호화할 수 없게 됩니다!${NC}"
    read -r -p "기존 설정을 백업하고 키를 새로 생성하시겠습니까? (y/N): " CONFIRM
    if [[ "${CONFIRM}" =~ ^[Yy]$ ]]; then
        BACKUP_FILE="${ENV_FILE}.bak.$(date +%Y%m%d%H%M%S)"
        cp -p "${ENV_FILE}" "${BACKUP_FILE}"
        chmod 600 "${BACKUP_FILE}"
        echo -e "${YELLOW}[정보] 기존 .env를 안전하게 백업했습니다 (${BACKUP_FILE}, 권한: 600).${NC}"
        GENERATE_NEW=true
    else
        echo -e "${GREEN}[정보] 기존 .env 설정을 유지합니다.${NC}"
    fi
else
    GENERATE_NEW=true
fi

# 3. 신규 키 생성 및 .env 작성
if [ "${GENERATE_NEW}" = "true" ]; then
    echo -e "${BLUE}[1/3] 암호화 키 및 데이터베이스 비밀번호 생성 중...${NC}"

    ENCRYPTION_KEY=$(openssl rand -hex 16)
    AUTH_SECRET=$(openssl rand -base64 32)
    DB_PASSWORD=$(openssl rand -hex 16)
    DB_USER="infisical"
    DB_NAME="infisical"
    INFISICAL_PORT="${INFISICAL_PORT:-8080}"
    BIND_HOST="${BIND_HOST:-127.0.0.1}"
    SITE_URL="${SITE_URL:-http://localhost:${INFISICAL_PORT}}"

    echo -e "${BLUE}[2/3] .env 파일 생성 중 (${ENV_FILE})...${NC}"
    cat <<EOF > "${ENV_FILE}"
# ==============================================================================
# Infisical Self-Hosted Environment Variables (Generated: $(date -u +"%Y-%m-%dT%H:%M:%SZ"))
# ==============================================================================

# 보안 암호화 키 (절대 분실/유출 금지)
ENCRYPTION_KEY=${ENCRYPTION_KEY}
AUTH_SECRET=${AUTH_SECRET}

# 이미지 및 서비스 접속 주소
INFISICAL_IMAGE=infisical/infisical:v0.167.8
BIND_HOST=${BIND_HOST}
INFISICAL_PORT=${INFISICAL_PORT}
SITE_URL=${SITE_URL}

# PostgreSQL Database
DB_USER=${DB_USER}
DB_PASSWORD=${DB_PASSWORD}
DB_NAME=${DB_NAME}
DB_CONNECTION_URI=postgresql://${DB_USER}:${DB_PASSWORD}@db:5432/${DB_NAME}

# Redis
REDIS_URL=redis://redis:6379

# 시스템 운영 파라미터
NODE_ENV=production
TELEMETRY_ENABLED=false
EOF

    chmod 600 "${ENV_FILE}"
    echo -e "${GREEN}✓ .env 파일이 안전하게 생성되었습니다 (권한: 600).${NC}"
fi

# 표시용 SITE_URL 추출
DISPLAY_URL=$(grep -E '^SITE_URL=' "${ENV_FILE}" 2>/dev/null | head -n 1 | cut -d= -f2- || echo "http://localhost:8080")
DISPLAY_URL="${DISPLAY_URL:-http://localhost:8080}"

# 4. 서비스 기동 여부 확인
echo -e "${BLUE}[3/3] Docker 환경 점검...${NC}"
if [ ${#DOCKER_CMD[@]} -eq 0 ]; then
    echo -e "${YELLOW}[경고] docker compose 명령어를 찾을 수 없습니다.${NC}"
    echo -e "Docker 설치 후 아래 명령어로 직접 기동하십시오:"
    echo -e "  cd ${SCRIPT_DIR} && docker compose up -d"
    exit 0
fi

echo -e "${GREEN}✓ Docker Compose 지원 확인 (${DOCKER_CMD[*]})${NC}"
read -r -p "지금 Infisical 서버 컨테이너를 기동하시겠습니까? (Y/n): " START_NOW
START_NOW="${START_NOW:-Y}"
if [[ "${START_NOW}" =~ ^[Yy]$ ]]; then
    echo -e "${BLUE}컨테이너 백그라운드 기동 실행 중...${NC}"
    cd "${SCRIPT_DIR}"
    "${DOCKER_CMD[@]}" up -d
    echo ""
    echo -e "${GREEN}================================================================${NC}"
    echo -e "${GREEN}  ✓ Infisical 서버 기동 명령이 완료되었습니다!${NC}"
    echo -e "${GREEN}================================================================${NC}"
    echo -e "  - 웹 대시보드 접속: ${BLUE}${DISPLAY_URL}${NC}"
    echo -e "  - 상태 확인:        ${YELLOW}cd ${SCRIPT_DIR} && ${DOCKER_CMD[*]} ps${NC}"
    echo -e "  - 로그 모니터링:    ${YELLOW}cd ${SCRIPT_DIR} && ${DOCKER_CMD[*]} logs -f${NC}"
    echo -e "  - 다음 단계:        브라우저 접속 후 최초 관리자(Admin) 계정을 생성하십시오."
    echo ""
    exit 0
fi

echo -e "${GREEN}설정이 완료되었습니다. 언제든지 'cd ${SCRIPT_DIR} && ${DOCKER_CMD[*]} up -d' 로 기동 가능합니다.${NC}"
