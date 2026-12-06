# Repo Manager

레포지토리 및 브랜치 마이그레이션/동기화(Branch Migration & Sync) 파이프라인 웹 대시보드입니다.
`from-repo from-branch to-repo to-branch` 형태의 대량 작업 목록을 입력받아, **사전 존재 여부 검증(Dry-Run)** 후 **Jenkins를 통해 작업을 실행하고 파일 기반 실행 이력을 관리**합니다.

---

## 주요 기능

- **배치 입력 지원**
  - `from-repo from-branch to-repo to-branch` 다중 라인 입력 (공백/탭/쉼표 구분, `#` 주석 무시)
  - `.txt`, `.csv`, `.tsv` 파일 선택 및 텍스트 영역 **드래그 앤 드롭** 업로드
- **실시간 Dry-Run 사전 검증 (`POST /api/dry-run`)**
  - `repo-scope` 백엔드 병렬 검증 (`asyncio` 동시 요청, 최대 10건) 또는 내장 시뮬레이터(Mock) 지원
  - Ready / Warning(덮어쓰기 주의) / Error(구문 오류·존재하지 않는 소스) 상태 구분 및 필터/검색
  - `repo-scope`가 설정된 상태에서 검증 서버 장애 시 가짜 통과(Mock)로 폴백하지 않고 명시적 `VERIFICATION_FAILED` 차단
  - 검증 후 입력 내용을 수정하면 기존 검증 상태를 자동 무효화하여 불일치 실행 방지
- **Jenkins 파이프라인 실행 연동 (`POST /api/execute`)**
  - 서버 설정(`config.yaml` 또는 환경변수)의 Jenkins URL/자격증명만 사용하여 `buildWithParameters` 호출 (클라이언트 임의 URL/토큰 유출 방지)
  - 오류 항목 제외 및 덮어쓰기 허용 옵션, Jenkins HTTP 4xx/5xx 실패와 미연동 시뮬레이션(`SIMULATED`) 명확히 구분
- **영구 실행 이력 및 재수행/삭제**
  - 원자적 JSON 파일 저장(`data/history/exec-{ms}-{hex}.json`)으로 동시 실행 충돌 방지
  - 실행 이력 모달에서 과거 내역 조회, **[재수행]**(원본 입력 즉시 복원), **[삭제]** 지원
- **Gerrit / GitHub 메타데이터 동기화 API (선택 사항)**
  - `config.yaml`에 `gerrit_instances` 또는 `github_instances`를 설정하면 APScheduler로 주기 동기화 및 SQLite 저장 (WAL + FK `CASCADE` 적용)

---

## 빠른 시작 (Python 직접 실행)

```bash
cd repo-manager

# 의존성 설치
pip install -r requirements.txt

# 실행 (기본 포트: 8081)
python3 run.py
# 또는
./run.sh

# 개발 모드 (핫 리로드 활성화)
RELOAD=true python3 run.py
```

- 웹 대시보드: **http://localhost:8081**
- 헬스 체크: **http://localhost:8081/health**

---

## Docker 실행

`config.yaml` 없이 환경 변수만으로 바로 실행할 수 있으며, 데이터는 Docker named volume(`repo_manager_data`)에 저장됩니다.

```bash
cd repo-manager

# 기본 실행 (127.0.0.1:8081 바인딩)
docker compose up -d --build

# Jenkins 연동 환경변수 지정 예시
JENKINS_URL=http://jenkins.internal:9090 \
JENKINS_JOB=repo-sync-pipeline \
JENKINS_USER=admin \
JENKINS_TOKEN=your-api-token \
docker compose up -d --build
```

> `config.yaml` 파일을 마운트하려면 먼저 `cp config.yaml.example config.yaml`로 파일을 생성한 뒤 [docker-compose.yml](./docker-compose.yml)의 볼륨 주석을 해제하세요.

### 개발 모드 (Docker)

```bash
docker compose -f docker-compose.dev.yml up -d --build
```

- `./app:/app/app` 마운트 및 `--reload`로 코드 수정 시 자동 재시작됩니다.

---

## 설정 (`config.yaml` 및 환경 변수)

설정 우선순위: **기본값 < `config.yaml` < 환경 변수**

전체 예시는 [config.yaml.example](./config.yaml.example)을 참고하세요.

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `CONFIG_PATH` | `./config.yaml` | YAML 설정 파일 경로 |
| `DATA_DIR` | `./data` | SQLite DB 및 실행 이력(`history/`) 저장 경로 |
| `HOST` / `PORT` | `0.0.0.0` / `8081` | Python 직접 실행 시 바인딩 주소/포트 |
| `RELOAD` | `false` | `true` 설정 시 Uvicorn 개발용 자동 리로드 활성 |
| `JENKINS_URL` | `http://localhost:9090` | Jenkins 서버 주소 |
| `JENKINS_JOB` | `repo-sync-pipeline` | 실행할 Jenkins 파이프라인 Job 이름 |
| `JENKINS_USER` | `admin` | Jenkins 인증 사용자명 |
| `JENKINS_TOKEN` | _(비어 있음)_ | Jenkins API 토큰 (미설정 시 시뮬레이션 모드) |
| `REPO_SCOPE_URL` | _(비어 있음)_ | 외부 `repo-scope` 검증 백엔드 URL (미설정 시 Mock 시뮬레이터) |
| `SYNC_INTERVAL_MINUTES` | `30` | Gerrit/GitHub 메타데이터 동기화 주기(분) |

---

## API 엔드포인트

### 시스템 & Branch Migration / Sync API
| Method | Path | 설명 |
|---|---|---|
| `GET` | `/health` | 서비스 상태 헬스 체크 |
| `POST` | `/api/dry-run` | 배치 목록 사전 검증 (Ready / Warning / Error 판별) |
| `POST` | `/api/execute` | Jenkins 파이프라인 트리거 및 실행 이력 저장 |
| `GET` | `/api/history` | 최근 실행 이력 요약 목록 및 전체 건수 조회 |
| `GET` | `/api/history/{id}` | 개별 실행 이력 상세 및 원본 입력 로드 (재수행용) |
| `DELETE` | `/api/history/{id}` | 실행 이력 파일 삭제 |
| `GET` | `/api/jenkins/config` | Jenkins 및 `repo-scope` 연동 설정 상태 조회 |

### 레포지토리 메타데이터 API (`sqlalchemy` 설치 및 소스 설정 시 활성)
| Method | Path | 설명 |
|---|---|---|
| `GET` | `/api/stats` | 전체 소스/레포/브랜치 통계 |
| `GET` | `/api/sources` | 등록된 소스 목록 및 레포 수 |
| `GET` | `/api/repositories` | 레포 목록 (`source_id`, `search`, `state` 필터) |
| `GET` | `/api/repositories/{id}` | 레포 상세 (브랜치, 권한, Gerrit 상속 체인; 미존재 시 404) |
| `GET` | `/api/inheritance` | Gerrit 프로젝트 권한 상속 트리 |
| `POST` | `/api/sync` | 수동 동기화 트리거 (중복 실행 방지 락 적용) |

---

## 테스트 실행

```bash
cd repo-manager
python3 -m unittest discover -s tests -v
```

---

## 운영 명령어

```bash
# 로그 확인
docker compose logs -f

# 볼륨(DB 및 실행 이력) 초기화 후 재시작
docker compose down -v
docker compose up -d
```
