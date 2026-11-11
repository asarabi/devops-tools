# Infisical 기반 중앙 시크릿 관리 시스템 및 클라이언트 연동 가이드

사내 여러 CI/CD 빌드 노드, Jenkins 파이프라인, 자동화 시스템(Python, Bash)에서 Gerrit 및 GitHub 등 외부 시스템 접근 시 `.env` 파일에 시크릿을 하드코딩하던 방식을 탈피하고, 모던 시크릿 매니저인 **Infisical(Self-Hosted)**을 통해 런타임에 안전하게 시크릿을 주입받아 동작하도록 마이그레이션하는 통합 가이드입니다.

---

## 1. 아키텍처 및 동작 원리

```text
┌─────────────────────────────────────────────────────────────┐
│             Infisical 중앙 서버 (Self-Hosted)               │
│  ┌───────────────────────┐  ┌─────────────┐  ┌───────────┐  │
│  │ Infisical Core (8080) │  │ Postgres 15 │  │  Redis 7  │  │
│  └───────────────────────┘  └─────────────┘  └───────────┘  │
└──────────────────────────────▲──────────────────────────────┘
                               │ Machine Identity (Universal Auth)
                               │ (TLS/REST API - Zero-Disk 메모리 주입)
        ┌──────────────────────┴──────────────────────┐
        │                                             │
┌───────┴────────────────────────┐   ┌────────────────┴────────────────────────┐
│  CI/CD 빌드 노드 (Git 인증)    │   │  자동화 시스템 / 컨테이너 (Python/Bash) │
│  - setup-git-auth.sh           │   │  - run-with-secrets.sh                  │
│  - ~/.netrc (Gerrit / GitHub)  │   │  - secret_manager.py (Python SDK)       │
│  - 무인증 git clone/fetch/push │   │  - 환경변수 런타임 메모리 주입          │
└────────────────────────────────┘   └─────────────────────────────────────────┘
```

---

## 2. 디렉토리 구조

```text
devops-tools/infisical/
├── README.md                      # 전체 구축 및 마이그레이션 운영 가이드 (본 문서)
│
├── server/                        # [산출물 A] Infisical Self-Hosted 서버 환경
│   ├── docker-compose.yml         # Infisical Standalone Core, PostgreSQL, Redis
│   ├── .env.example               # 서버 필수 환경변수 템플릿
│   └── init.sh                    # 원클릭 암호화 키 생성 및 기동 헬퍼 스크립트
│
└── client/                        # [산출물 B] 클라이언트 빌드 노드 및 런타임 연동 도구
    ├── setup-git-auth.sh          # Git(~/.netrc) 동적 인증 자동화 스크립트
    ├── run-with-secrets.sh        # 무디스크(Zero-Disk) 런타임 시크릿 주입 래퍼
    ├── secret_manager.py          # Python 코드 내 시크릿 조회 헬퍼 모듈 (SDK/Fallback)
    ├── pyproject.toml             # uv 기반 Python 프로젝트 설정
    ├── requirements.txt           # Python 라이브러리 목록
    └── .env.example               # 클라이언트 Machine Identity 설정 템플릿
```

---

## 3. 서버 최초 구축 및 관리자 설정 (`server/`)

### 3.1. 원클릭 초기화 및 서버 기동

`server/init.sh` 스크립트를 실행하면 32자리 프로젝트 암호화 키(`ENCRYPTION_KEY`)와 JWT 서명 키(`AUTH_SECRET`), 데이터베이스 비밀번호를 자동으로 안전하게 생성하고 서비스를 기동합니다:

```bash
cd devops-tools/infisical/server

# 실행 권한 부여 및 초기화
./init.sh
```

- 수동 기동 명령어:
  ```bash
  docker compose up -d
  ```
- 서비스 상태 확인:
  ```bash
  docker compose ps
  ```

### 3.2. 최초 관리자(Super Admin) 계정 생성

1. 브라우저에서 **`http://<SERVER_IP>:8080`** 접속
2. 최초 접속 시 **Sign Up** 화면이 표시됩니다.
   - 이름, 이메일, 마스터 패스워드 입력
   - 생성된 복구 코드(Recovery Code)를 안전한 곳에 보관
3. 조직(Organization) 이름을 입력하여 생성을 완료합니다 (예: `MyCompany-DevOps`).

---

## 4. Infisical 웹 UI 설정 및 Machine Identity 발급

빌드 노드나 자동화 컨테이너가 사람의 개입 없이 안전하게 시크릿을 가져오기 위해 **Machine Identity (Universal Auth)**를 발급합니다.

### 4.1. 프로젝트 생성 및 시크릿 등록

1. 좌측 메뉴에서 **Projects** -> **Add New Project** 클릭 (예: `ci-cd-pipelines`).
2. 프로젝트 진입 후 환경 선택 (기본: `Production`, `Staging`, `Development`).
3. **Secrets** 메뉴에서 필요한 시크릿 등록:
   - `GERRIT_PASSWORD`: Gerrit HTTP Password
   - `GERRIT_USERNAME`: Gerrit 계정명 (예: `builder-bot`)
   - `GITHUB_TOKEN`: GitHub Personal Access Token (PAT)
   - `GITHUB_USERNAME`: GitHub 계정명 (예: `git` 또는 사내 봇 계정)
   - 기타 애플리케이션 시크릿 (DB_PASSWORD, API_KEY 등)

### 4.2. Machine Identity 발급 절차

1. 좌측 메뉴의 **Access Control** -> **Machine Identities** 탭으로 이동.
2. **Add Identity** 버튼 클릭:
   - **Name**: `cicd-build-nodes`
   - **Auth Method**: `Universal Auth` 선택
3. 생성된 Identity의 **Settings** -> **Add Client Secret** 클릭:
   - 만료 기한 설정 (권장: 1년 또는 무제한)
   - 발급되는 **Client ID**와 **Client Secret**을 복사 (Client Secret은 창을 닫으면 다시 볼 수 없으므로 즉시 안전하게 보관)
4. **Project Access** 설정:
   - 대상 프로젝트(`ci-cd-pipelines`)에 해당 Identity 추가
   - 권한: `Viewer` 또는 시크릿 읽기 권한(Read-Only) 부여

---

## 5. 클라이언트 연동 및 마이그레이션 가이드 (Before & After)

### 5.1. Git 인증 자동화 (`client/setup-git-auth.sh`)

기존에는 빌드 노드마다 `.env`나 전역 Git 설정에 토큰을 남겨두었으나, `setup-git-auth.sh`를 사용하면 빌드 시작 시에만 Infisical에서 시크릿을 가져와 `chmod 600` 권한의 `~/.netrc`를 생성합니다.

#### Before (기존 방식)
```bash
# [AS-IS] .env 파일에 하드코딩된 토큰을 읽거나 URL에 비밀번호 노출
source .env
git clone https://${GERRIT_USER}:${GERRIT_PASSWORD}@gerrit.mycompany.com/my-repo.git
```

#### After (개선 방식)
```bash
# [TO-BE] Infisical Machine Identity 환경변수만 제공 후 스크립트 호출
export INFISICAL_API_URL="http://infisical.mycompany.com:8080"
export INFISICAL_CLIENT_ID="<CLIENT_ID>"
export INFISICAL_CLIENT_SECRET="<CLIENT_SECRET>"

# ~/.netrc 동적 생성 (Gerrit, GitHub 무인증 연동 활성화)
./client/setup-git-auth.sh

# 이제 URL에 비밀번호를 넣지 않아도 표준 HTTPS 명령어가 인증 통과
git clone https://gerrit.mycompany.com/my-repo.git
git clone https://github.com/mycompany/private-repo.git
```

---

### 5.2. 애플리케이션 실행 래퍼 (`client/run-with-secrets.sh`)

호스트나 컨테이너 디스크에 `.env` 파일을 복사/저장하지 않고, **프로세스 메모리에만 환경변수를 직접 주입(Zero-Disk)**합니다.

#### Before (기존 방식)
```dockerfile
# [AS-IS Dockerfile] 이미지 빌드 시 또는 컨테이너 실행 시 .env 파일 마운트
COPY .env /app/.env
CMD ["python", "main.py"]
```
```bash
# [AS-IS Shell] 로컬 .env 파일을 source
source /path/to/.env
python3 sync_worker.py
```

#### After (개선 방식)
```bash
# [TO-BE] Infisical run 래퍼 스크립트를 통해 메모리 직접 주입
export INFISICAL_API_URL="http://infisical.mycompany.com:8080"
export INFISICAL_CLIENT_ID="<CLIENT_ID>"
export INFISICAL_CLIENT_SECRET="<CLIENT_SECRET>"

# 디스크에 .env 파일 없이 실행
./client/run-with-secrets.sh python3 sync_worker.py
```

Jenkins 파이프라인 예시:
```groovy
pipeline {
    agent any
    environment {
        INFISICAL_API_URL = 'http://infisical.mycompany.com:8080'
        INFISICAL_CREDENTIALS = credentials('infisical-machine-identity') // Client ID & Secret
    }
    stages {
        stage('Build & Test') {
            steps {
                sh '''
                    export INFISICAL_CLIENT_ID="${INFISICAL_CREDENTIALS_USR}"
                    export INFISICAL_CLIENT_SECRET="${INFISICAL_CREDENTIALS_PSW}"
                    
                    # 1. Git 인증 세팅
                    ./client/setup-git-auth.sh
                    
                    # 2. 시크릿 주입하여 스크립트 실행
                    ./client/run-with-secrets.sh pytest tests/
                '''
            }
        }
    }
}
```

---

### 5.3. Python 코드 내 직접 호출 (`client/secret_manager.py`)

Python 애플리케이션 코드 내부에서 동적으로 시크릿을 조회해야 하는 경우 `SecretManager` 헬퍼 클래스를 사용합니다.

#### 의존성 설치 (`uv` 기반)
```bash
# uv를 이용한 초고속 패키지 설치
uv pip install -r client/requirements.txt
# 또는
uv add infisical-python python-dotenv
```

#### Before (기존 방식)
```python
# [AS-IS] 로컬 .env 파일에 의존
import os
from dotenv import load_dotenv

load_dotenv()
gerrit_pass = os.environ.get("GERRIT_PASSWORD")
github_token = os.environ.get("GITHUB_TOKEN")
```

#### After (개선 방식)
```python
# [TO-BE] SecretManager 싱글톤 클래스 활용 (원격 캐싱 + 장애 시 로컬 Fallback 지원)
from secret_manager import SecretManager

secrets = SecretManager.get_instance()

# 단일 시크릿 조회 (Infisical -> 캐시 -> os.environ 순 자동 조회)
gerrit_pass = secrets.get_secret("GERRIT_PASSWORD")
github_token = secrets.get_secret("GITHUB_TOKEN", default="fallback-token")

# 또는 os.environ에 일괄 주입하여 레거시 코드와 100% 호환
secrets.inject_to_environ()
```

---

## 6. 보안 및 장애 대응 (High Availability & Fallback)

1. **무디스크(Zero-Disk) 보안**:
   - `run-with-secrets.sh`는 `infisical run`을 통해 자식 프로세스의 메모리 영역에만 환경변수를 할당하므로, 컨테이너 종료 후 디스크에 자격 증명 흔적이 남지 않습니다.
2. **CI/CD 로그 마스킹**:
   - `setup-git-auth.sh` 및 `run-with-secrets.sh`는 내부적으로 `set +x`를 강제 실행하여, Jenkins나 GitHub Actions의 트레이스 로그에 토큰 평문이 노출되는 사고를 차단합니다.
3. **네트워크 장애 대비 로컬 Fallback**:
   - 만약 Infisical 중앙 서버 점검 또는 네트워크 순단이 발생하면, 클라이언트 도구들은 자동으로 비상용 로컬 `.env` 파일을 감지하여 Fallback으로 전환되므로 빌드 작업이 전면 중단되지 않습니다.

