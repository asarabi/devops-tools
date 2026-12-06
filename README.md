# DevOps Tools

DevOps 자동화, 형상 관리, 인프라 모니터링 및 중앙 시크릿 관리를 위한 통합 도구 모음입니다.

---

## 구성 요소 (Components)

| 컴포넌트 | 설명 | 기본 포트 | 기술 스택 | 상세 가이드 |
|---|---|---|---|---|
| **[repo-manager](./repo-manager)** | 브랜치 마이그레이션/동기화(Branch Sync) & Gerrit/GitHub 메타데이터 관리 대시보드 | `8081` | Python (FastAPI, SQLAlchemy, httpx), HTML/CSS/JS | [README](./repo-manager/README.md) |
| **[service-viewer](./service-viewer)** | 커스텀 systemd 서비스 & Docker 컨테이너 통합 모니터링/제어 대시보드 + Prometheus Exporter | `8082` | Python (FastAPI, Pure-Python Docker Client), systemd, Docker | [README](./service-viewer/README.md) |
| **[jenkins](./jenkins)** | LTS JDK17 및 보안 검증 플러그인 122개 버전 고정 기반 재현 가능한 Jenkins CI/CD 환경 | `9090` | Docker, Jenkins `2.541.3-lts-jdk17`, Docker Compose | [README](./jenkins/README.md) |
| **[infisical](./infisical)** | Self-Hosted 중앙 시크릿 매니저 및 CI/CD 무디스크(Zero-Disk) 런타임 주입 도구 | `8080` | Docker Compose, Infisical, Bash, Python (`uv` / `infisicalsdk`) | [README](./infisical/README.md) |

---

## 1. Repo Manager (Branch Migration & Sync Pipeline)

대량의 `from-repo from-branch to-repo to-branch` 마이그레이션 목록을 입력받아 **사전 검증(Dry-Run)** 후 **Jenkins 파이프라인을 트리거**하고, 파일 기반 원자적 실행 이력을 관리합니다.

- **실행 방법**:
  ```bash
  cd repo-manager
  pip install -r requirements.txt
  python3 run.py            # 운영 모드 (http://localhost:8081)
  RELOAD=true python3 run.py  # 개발 모드 (자동 리로드)
  # 또는 Docker 실행
  docker compose up -d --build
  ```
- **주요 기능**:
  - 다중 라인 입력 및 `.txt`/`.csv`/`.tsv` 파일 업로드·드래그 앤 드롭
  - `repo-scope` 병렬 검증(장애 시 안전 차단) 및 내장 Mock 시뮬레이터 지원
  - 서버 설정 기반 Jenkins `buildWithParameters` 연동 (SSRF/토큰 유출 방지, `QUEUED`/`FAILED`/`SIMULATED` 상태 구분)
  - 원자적 실행 이력(`data/history/exec-*.json`) 조회, **재수행(Rerun)** 및 **삭제**
  - 선택적 Gerrit(HTTP/SSH) & GitHub 메타데이터 주기 동기화 API (SQLite WAL + FK `CASCADE`)

---

## 2. Service Viewer (systemd & Docker Dashboard)

OS 기본 400여 개 시스템 서비스를 배제하고, **내가 등록한 커스텀 systemd 서비스 및 Docker 컨테이너만** 직관적인 카드 UI로 모니터링·제어합니다. 컨테이너로 배포할 때는 `DOCKER_ONLY=true` 전용 모드로 자동 전환됩니다.

- **실행 방법**:
  ```bash
  cd service-viewer
  pip install -r requirements.txt
  python3 run.py            # 일반 유저 모드 (조회/로그)
  ./run.sh                  # ROOT 모드 (systemd 제어/Unit 편집)
  ./install-service.sh      # systemd 영구 데몬 설치 (경로/Python 자동 치환)
  ./docker-run.sh           # Docker 전용 모드 (DOCKER_ONLY=true, http://localhost:8082)
  ```
- **주요 기능**:
  - 시스템(`/etc/systemd/system`) 및 사용자(`~/.config/systemd/user`) 커스텀 서비스 자동 감지·제어·Unit 편집
  - Docker 컨테이너 실시간 병렬 메트릭(CPU%, 캐시 제외 RAM, Net I/O, Block I/O) 및 생명주기 제어
  - 대시보드 본체(`service-viewer.service` / `service-viewer` 컨테이너) 자체 보호 및 Inspect 민감 환경변수 마스킹
  - `/metrics` 표준 Prometheus Exporter (`docker_daemon_up` 포함, 기본 live-only)

---

## 3. Jenkins (Docker Setup)

`jenkins/jenkins:2.541.3-lts-jdk17` 베이스 이미지와 의존성이 해결된 **122개 플러그인** 버전을 고정하여 재현 가능한 Jenkins 환경을 제공합니다.

- **실행 방법**:
  ```bash
  cd jenkins
  docker compose up -d --build
  ```
  - Jenkins 웹 UI: `http://127.0.0.1:9090` (외부 바인딩 시 `BIND_HOST=0.0.0.0`)
- **주요 특징**:
  - 보안 취약 플러그인(`ssh`, `ghprb`, `extended-choice-parameter`)을 안전한 대안(`ssh-steps`, `github-branch-source`, `uno-choice`)으로 교체
  - `/usr/bin/tini --` + `gosu` 엔트리포인트로 정상 `SIGTERM` 전달 및 필요 시에만 볼륨 소유권 보정
  - `JAVA_OPTS` 메모리 제한, 헬스 체크 및 `./scripts/lock-plugins.sh` 버전 고정 자동화 스크립트 포함

---

## 4. Infisical (Centralized Secret Management & Injection)

Gerrit(HTTP Password), GitHub(PAT) 등의 시크릿을 `.env`에 하드코딩하지 않고, Infisical 중앙 서버에서 **Machine Identity (Universal Auth 2단계 로그인)**로 런타임에 안전하게 주입합니다.

- **서버 초기화 및 기동**:
  ```bash
  cd infisical/server
  ./init.sh                 # umask 077 + 권한 600 .env 생성 및 대화형 기동
  ```
  - Infisical 웹 대시보드: `http://localhost:8080`
- **클라이언트 연동 도구 (`infisical/client`)**:
  - `lib/common.sh`: 공통 stderr 로깅, `source` 미사용 안전 `.env` 파서, Universal Auth 로그인 헬퍼
  - `setup-git-auth.sh`: 마커 블록 기반 `~/.netrc` 동적 생성(`chmod 600`, 기존 `default`/타 호스트 보존) 및 `--cleanup` 정리
  - `run-with-secrets.sh`: Zero-Disk 메모리 시크릿 주입 래퍼 + 서버 장애 시 안전한 로컬 `.env` Fallback
  - `secret_manager.py`: 최신 공식 `infisicalsdk` 우선 지원, 경로별 TTL 스레드 안전 캐싱 Python 헬퍼 (`uv` 호환)

---

## 전체 테스트 실행

각 컴포넌트는 외부 서버나 호스트 데몬을 변경하지 않는 독립적인 단위/통합 테스트를 제공합니다.

```bash
# 1. Service Viewer (24 tests)
(cd service-viewer && python3 -m unittest discover -s tests -v)

# 2. Repo Manager (11 tests)
(cd repo-manager && python3 -m unittest discover -s tests -v)

# 3. Infisical Client (6 tests — Python + Bash 통합 테스트)
(cd infisical/client && python3 -m unittest discover -s tests -v)
```

---

## 커밋 컨벤션 (Commit Convention)

본 저장소는 Conventional Commits 규칙을 준수합니다 (`feat`, `fix`, `refactor`, `docs`, `test`, `chore`, `ci`).  
상세 규칙은 [CLAUDE.md](./CLAUDE.md)를 참고하세요.
