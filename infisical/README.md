# Infisical 기반 중앙 시크릿 관리 시스템 및 클라이언트 연동 가이드

사내 여러 CI/CD 빌드 노드, Jenkins 파이프라인, 자동화 시스템(Python, Bash)에서 Gerrit 및 GitHub 등 외부 시스템 접근 시 `.env` 파일에 시크릿을 하드코딩하던 방식을 탈피하고, **Infisical(Self-Hosted)**을 통해 런타임에 안전하게 시크릿을 주입받아 동작하도록 마이그레이션하는 통합 가이드입니다.

---

## 1. 아키텍처 및 동작 원리

```text
┌─────────────────────────────────────────────────────────────┐
│             Infisical 중앙 서버 (Self-Hosted)               │
│  ┌───────────────────────┐  ┌─────────────┐  ┌───────────┐  │
│  │ Infisical Core (8080) │  │ Postgres 15 │  │  Redis 7  │  │
│  └───────────────────────┘  └─────────────┘  └───────────┘  │
│        (운영 시 앞단에 Nginx/Caddy HTTPS 리버스 프록시 권장)  │
└──────────────────────────────▲──────────────────────────────┘
                               │ Machine Identity (Universal Auth)
                               │ 2단계 로그인 -> 단기 INFISICAL_TOKEN 발급
        ┌──────────────────────┴──────────────────────┐
        │                                             │
┌───────┴────────────────────────┐   ┌────────────────┴────────────────────────┐
│  CI/CD 빌드 노드 (Git 인증)    │   │  자동화 시스템 / 컨테이너 (Python/Bash) │
│  - setup-git-auth.sh           │   │  - run-with-secrets.sh (Zero-Disk 주입) │
│  - ~/.netrc 마커 관리 (600)    │   │  - secret_manager.py (`infisicalsdk`)   │
│  - 종료 시 `--cleanup` 정리    │   │  - 서버 장애 시 안전 .env Fallback      │
└────────────────────────────────┘   └─────────────────────────────────────────┘
```

---

## 2. 디렉토리 구조

```text
devops-tools/infisical/
├── README.md                      # 전체 구축 및 마이그레이션 운영 가이드 (본 문서)
│
├── server/                        # [산출물 A] Infisical Self-Hosted 서버 환경
│   ├── docker-compose.yml         # Infisical Core(버전 고정), PostgreSQL 15, Redis 7
│   ├── .env.example               # 서버 필수 환경변수 템플릿
│   └── init.sh                    # 암호화 키 생성(umask 077) 및 대화형 기동 스크립트
│
└── client/                        # [산출물 B] 클라이언트 빌드 노드 및 런타임 연동 도구
    ├── lib/common.sh              # 공통 로깅(stderr), 안전한 .env 파서, Universal Auth 헬퍼
    ├── setup-git-auth.sh          # Git(~/.netrc) 마커 기반 동적 인증 및 --cleanup 스크립트
    ├── run-with-secrets.sh        # 무디스크(Zero-Disk) 런타임 시크릿 주입 래퍼
    ├── secret_manager.py          # Python 시크릿 조회 헬퍼 모듈 (`infisicalsdk` + TTL 캐시)
    ├── pyproject.toml             # uv / hatchling 호환 Python 프로젝트 설정
    ├── requirements.txt           # Python 의존성 목록
    ├── .env.example               # 클라이언트 Machine Identity 설정 템플릿
    └── tests/test_client.py       # Python 모듈 및 셸 스크립트 단위/통합 테스트
```

---

## 3. 서버 최초 구축 및 관리자 설정 (`server/`)

### 3.1. 초기화 및 서버 기동

`server/init.sh` 스크립트는 `umask 077` 환경에서 32자 프로젝트 암호화 키(`ENCRYPTION_KEY`), JWT 서명 키(`AUTH_SECRET`), DB 비밀번호(`DB_PASSWORD`)를 안전하게 생성하여 `server/.env` (권한 `600`)를 만들고, Docker Compose 기동 여부를 대화형으로 확인합니다.

```bash
cd devops-tools/infisical/server

# 실행 권한 부여 및 대화형 초기화
chmod +x init.sh
./init.sh
```

> **주의**: 기존 `postgres_data` 볼륨이 이미 생성된 상태에서 `ENCRYPTION_KEY`나 `DB_PASSWORD`를 재생성하면 DB 접속이 실패하고 기존 시크릿을 복호화할 수 없게 됩니다. 키 변경이 필요하면 백업 후 신중히 진행하세요.

- 수동 기동 및 상태 확인:
  ```bash
  docker compose up -d
  docker compose ps
  docker compose logs -f infisical
  ```
- 기본 바인딩은 `127.0.0.1:8080`입니다. 외부 접속이 필요하면 `.env`에 `BIND_HOST=0.0.0.0`과 `SITE_URL=https://<도메인>`(리버스 프록시 뒤 TLS 권장)을 설정하세요.

### 3.2. 최초 관리자(Super Admin) 계정 생성

1. 브라우저에서 **`http://localhost:8080`** (또는 설정한 `SITE_URL`) 접속
2. 최초 접속 시 **Sign Up** 화면에서 관리자 계정을 생성하고 복구 코드(Recovery Code)를 안전하게 보관
3. 조직(Organization) 생성 완료 (예: `MyCompany-DevOps`)
4. 이후 신규 회원가입 허용/초대 전용 정책은 **Server Admin Console** 웹 UI에서 관리할 수 있습니다.

---

## 4. Infisical 웹 UI 설정 및 Machine Identity 발급

### 4.1. 프로젝트 생성 및 시크릿 등록

1. 좌측 메뉴에서 **Projects** -> **Add New Project** 클릭 (예: `ci-cd-pipelines`).
2. **Project Settings**에서 **Project ID**를 복사해 둡니다 (`INFISICAL_PROJECT_ID`에 필수 입력).
3. 대상 환경(`prod`, `staging`, `dev`)의 **Secrets** 메뉴에 시크릿 등록:
   - `GERRIT_PASSWORD`: Gerrit HTTP Password
   - `GERRIT_USERNAME`: Gerrit 계정명 (예: `builder-bot`)
   - `GITHUB_TOKEN`: GitHub Personal Access Token (PAT)
   - `GITHUB_USERNAME`: GitHub 계정명 (예: `git` 또는 사내 봇 계정)

### 4.2. Machine Identity 발급 절차

1. 조직 메뉴 **Access Control** -> **Machine Identities** -> **Create Identity** 클릭:
   - **Name**: `cicd-build-nodes`
   - **Authentication**: `Universal Auth` 선택
2. **Add Client Secret** 클릭 후 발급된 **Client ID**와 **Client Secret**을 즉시 안전하게 보관합니다.
3. 대상 프로젝트의 **Access Control -> Machine Identities**에서 해당 Identity를 추가하고 `Viewer`(읽기 전용) 권한을 부여합니다.

---

## 5. 클라이언트 연동 및 마이그레이션 가이드 (Before & After)

> Universal Auth 방식에서는 **`INFISICAL_PROJECT_ID`**를 함께 지정해야 CLI/SDK가 대상 프로젝트를 정확히 식별합니다.

### 5.1. Git 인증 자동화 (`client/setup-git-auth.sh`)

#### Before (기존 방식)
```bash
source .env
git clone https://${GERRIT_USER}:${GERRIT_PASSWORD}@gerrit.mycompany.com/my-repo.git
```

#### After (개선 방식)
```bash
export INFISICAL_API_URL="http://infisical.mycompany.com:8080"
export INFISICAL_PROJECT_ID="<PROJECT_ID>"
export INFISICAL_ENV="prod"
export INFISICAL_CLIENT_ID="<CLIENT_ID>"
export INFISICAL_CLIENT_SECRET="<CLIENT_SECRET>"

# ~/.netrc의 관리 블록만 안전하게 생성/갱신 (권한 600, 기존 다른 호스트/default 설정 보존)
./client/setup-git-auth.sh

git clone https://gerrit.mycompany.com/my-repo.git
git clone https://github.com/mycompany/private-repo.git

# 공용 빌드 에이전트에서는 작업 종료 시 관리 블록만 즉시 정리
./client/setup-git-auth.sh --cleanup
```

---

### 5.2. 무디스크(Zero-Disk) 실행 래퍼 (`client/run-with-secrets.sh`)

2단계 Universal Auth 로그인(`infisical login` -> 단기 `INFISICAL_TOKEN`) 후 `infisical run -- <cmd>`로 자식 프로세스 메모리에만 환경변수를 주입합니다. 서버 연결이나 인증이 실패하면 `exec` 전에 감지하여 안전한 `.env` 파서(`source` 미사용)로 로컬 Fallback 전환합니다.

#### Before (기존 방식)
```dockerfile
COPY .env /app/.env
CMD ["python", "main.py"]
```

#### After (개선 방식)
```bash
export INFISICAL_API_URL="http://infisical.mycompany.com:8080"
export INFISICAL_PROJECT_ID="<PROJECT_ID>"
export INFISICAL_ENV="prod"
export INFISICAL_CLIENT_ID="<CLIENT_ID>"
export INFISICAL_CLIENT_SECRET="<CLIENT_SECRET>"

# 디스크에 .env 파일 없이 실행 (래퍼 로그는 stderr로 분리되어 명령 stdout 유지)
./client/run-with-secrets.sh python3 sync_worker.py
```

#### Jenkins 파이프라인 예시 (빌드 종료 후 `~/.netrc` 정리 포함)
```groovy
pipeline {
    agent any
    environment {
        INFISICAL_API_URL     = 'http://infisical.mycompany.com:8080'
        INFISICAL_PROJECT_ID  = '<PROJECT_ID>'
        INFISICAL_ENV         = 'prod'
        INFISICAL_CREDENTIALS = credentials('infisical-machine-identity')
    }
    stages {
        stage('Build & Test') {
            steps {
                sh '''
                    export INFISICAL_CLIENT_ID="${INFISICAL_CREDENTIALS_USR}"
                    export INFISICAL_CLIENT_SECRET="${INFISICAL_CREDENTIALS_PSW}"

                    ./client/setup-git-auth.sh
                    ./client/run-with-secrets.sh pytest tests/
                '''
            }
        }
    }
    post {
        always {
            // 공용 에이전트에 자격 증명이 남지 않도록 관리 블록만 정리
            sh './client/setup-git-auth.sh --cleanup'
        }
    }
}
```

---

### 5.3. Python 코드 내 직접 호출 (`client/secret_manager.py`)

#### 의존성 설치 (`uv` 기반)
```bash
cd devops-tools/infisical/client
uv pip install -r requirements.txt
# 또는
uv sync
```

#### 사용 예시
```python
from secret_manager import SecretManager

secrets = SecretManager.get_instance()

# 조회 순서: 인메모리 캐시(경로별 TTL) -> Infisical SDK -> os.environ(로컬 .env 포함) -> default
gerrit_pass = secrets.get_secret("GERRIT_PASSWORD")
github_token = secrets.get_secret("GITHUB_TOKEN", default="")

# 레거시 코드 호환이 필요할 때 os.environ에 일괄 주입
secrets.inject_to_environ()
```

---

## 6. 보안 및 장애 대응 요약

1. **무디스크 주입 & 정리**: `run-with-secrets.sh`는 메모리 주입만 수행하며, `~/.netrc`를 사용하는 `setup-git-auth.sh`는 `umask 077` + `chmod 600` + 마커 블록 관리 및 `--cleanup` 정리를 제공합니다.
2. **셸 인젝션 및 로그 유출 차단**:
   - 모든 셸 스크립트에서 `set +x`를 강제하고, Fallback `.env` 로딩 시 `source` 대신 안전한 키-값 파서를 사용합니다.
   - `run-with-secrets.sh`의 모든 안내 로그는 `stderr`로 출력되므로 래핑된 명령의 `stdout` 파이프라인을 오염시키지 않습니다.
3. **네트워크 장애 대비 Fallback**:
   - Infisical 서버 장애 또는 미설치 환경에서도 `${PWD}/.env`, `client/.env`, `~/.env.secrets`, `/etc/secrets/.env` 순으로 안전하게 Fallback 됩니다.
4. **테스트 실행**:
   ```bash
   cd devops-tools/infisical/client
   python3 -m unittest discover -s tests -v
   ```
