# Service Viewer

내가 등록한 커스텀 **systemd 서비스**와 **Docker 컨테이너**를 한눈에 모니터링·제어하는 경량 웹 대시보드입니다.  
Docker 컨테이너로 실행할 경우 `DOCKER_ONLY=true` 모드가 자동 활성화되어 **Docker 컨테이너 현황과 Prometheus 메트릭만 깔끔하게 표시**합니다.

---

## 주요 기능

### 1. ⚡ systemd 커스텀 서비스 관리 (호스트 실행 시)
- **자동 스캔**: `/etc/systemd/system/`(커스텀 유닛) 및 `~/.config/systemd/user/`(사용자 유닛, `--user` 스코프 지원) 자동 감지
- **실시간 상태 및 메트릭**: Running / Stopped / Failed / Enabled 배지, PID, 메모리 사용량, 실행 계정(User), 시작 시각
- **원클릭 제어**: 시작(`start`), 중지(`stop`), 재시작(`restart`), 리로드(`reload`), 부팅 자동실행 토글(`enable` / `disable`)
- **자체 보호(Self-Protection)**: `service-viewer.service` 자기 자신에 대한 웹 UI 중지·비활성화·삭제·덮어쓰기 차단
- **Unit 파일 편집기**: `.service` 파일 조회·수정 후 `systemctl daemon-reload` 및 선택적 재시작
- **로그 뷰어**: `journalctl` 최근 50~500줄 조회 및 3초 주기 자동 갱신

> **운영 안전 정책**: 웹 UI에서는 실수로 서비스를 생성·삭제하는 사고를 방지하기 위해 생성/삭제 버튼을 숨겼습니다(API 엔드포인트는 유지되며 입력 검증 및 자체 보호가 적용됨).

### 2. 🐳 Docker 컨테이너 & Prometheus 메트릭
- **컨테이너 현황 & 병렬 메트릭 수집**: 모든 컨테이너(Running, Paused, Stopped)와 CPU%, 실제 메모리(페이지 캐시 제외), 네트워크 I/O, 블록 I/O, 포트 바인딩을 병렬로 수집
- **생명주기 제어 & 자체 보호**: Start, Stop, Restart, Pause, Unpause 지원 (`service-viewer` 자기 자신 컨테이너의 Stop/Pause 차단)
- **로그 & Inspect 상세 모달**: `docker logs` 조회(3초 자동 갱신) 및 네트워크/마운트/환경변수 Inspect 조회 (**민감한 환경변수 값 자동 마스킹**)
- **시뮬레이션 모드**: Docker 데몬에 연결할 수 없는 개발/미리보기 환경에서 UI 동작 테스트용 가상 컨테이너 표시 (`allow_simulation=false`로 비활성화 가능)
- **📊 Prometheus Exporter (`/metrics`)**:
  - 기본값으로 **실시간(Live) Docker 데몬 데이터만** 노출 (`docker_daemon_up` 0/1 게이지 포함, 오프라인 시 가상 데이터 노출 안 함)
  - 제공 메트릭: `docker_daemon_up`, `docker_container_status`, `docker_container_cpu_percentage`, `docker_container_memory_usage_bytes`, `docker_container_memory_limit_bytes`, `docker_container_network_rx_bytes`, `docker_container_network_tx_bytes`, `docker_container_block_read_bytes`, `docker_container_block_write_bytes`

---

## 프로젝트 구조

```text
service-viewer/
├── app/
│   ├── main.py                 # FastAPI 엔트리포인트 (/, /health, /metrics)
│   ├── api/
│   │   ├── services.py         # systemd REST API
│   │   └── docker.py           # Docker REST API & /api/docker/metrics
│   ├── core/
│   │   ├── config.py           # 환경변수 및 실행 모드 설정
│   │   ├── formatting.py       # 바이트 포맷팅 공용 유틸
│   │   ├── systemd.py          # systemd 검증/제어/원자적 저장
│   │   ├── docker_manager.py   # 호환용 파사드(Facade)
│   │   └── docker/             # client / metrics / prometheus / simulation / manager
│   ├── templates/index.html    # Jinja2 UI (DOCKER_ONLY 조건부 렌더링)
│   └── static/                 # CSS / JS
├── tests/                      # 격리된 단위 테스트 (Mock 기반)
├── Dockerfile
├── docker-compose.yml
├── docker-run.sh               # Docker 원클릭 빌드 & 실행
├── install-service.sh          # systemd 영구 데몬 설치 (현재 경로/Python 자동 치환)
├── run.py / run.sh
└── requirements.txt / requirements-dev.txt
```

---

## 빠른 시작

### 방법 1. Docker 컨테이너 모드 (Docker 전용 대시보드, 권장)

```bash
cd service-viewer
./docker-run.sh
# 또는
docker compose up -d --build
```

- 기본적으로 `127.0.0.1:8082`에 바인딩됩니다. 외부 접근이 필요하면 `BIND_HOST=0.0.0.0 docker compose up -d`로 실행하세요.
- 대시보드: `http://localhost:8082` / 헬스체크: `http://localhost:8082/health` / 메트릭: `http://localhost:8082/metrics`

### 방법 2. 호스트 로컬 실행 (systemd + Docker 통합)

```bash
cd service-viewer
python3 -m venv venv
venv/bin/pip install -r requirements.txt

# 일반 사용자 모드 (조회/로그)
venv/bin/python3 run.py

# 관리자(ROOT) 모드 (systemd 제어 및 Unit 수정 포함)
./run.sh
```

### 방법 3. 호스트 systemd 영구 데몬 등록

현재 디렉토리 경로와 Python 실행 경로(로컬 `venv` 우선)를 자동으로 반영해 `/etc/systemd/system/service-viewer.service`를 생성·등록합니다:

```bash
cd service-viewer
./install-service.sh
```

```bash
sudo systemctl status service-viewer
sudo systemctl restart service-viewer
journalctl -u service-viewer -f
```

---

## 환경변수 설정

| 변수명 | 기본값 | 설명 |
|---|---|---|
| `HOST` | `0.0.0.0` | Uvicorn 바인딩 주소 (`service-viewer.service`는 `127.0.0.1`) |
| `PORT` | `8082` | HTTP 포트 |
| `BIND_HOST` | `127.0.0.1` | `docker-compose.yml` 호스트 바인딩 IP |
| `RELOAD` | `false` | 개발 시 `true`로 설정하면 Uvicorn 자동 리로드 활성화 |
| `DOCKER_ONLY` | 자동 감지 | `true`면 Docker 탭만 표시 (`/.dockerenv` 존재 시 자동 활성) |
| `DOCKER_SOCKET` | `/var/run/docker.sock` | 로컬 Docker UNIX 소켓 경로 |
| `DOCKER_HOST` | *(미설정)* | 원격 Docker 데몬 주소 (`unix://`, `tcp://`, `http://`, `https://`) |

> **보안 주의**: Service Viewer는 자체 인증을 포함하지 않습니다. 로컬(`127.0.0.1`) 바인딩 또는 인증이 적용된 리버스 프록시(Nginx/Traefik + OAuth/Basic Auth) 뒤에서 운영하세요.

---

## Prometheus 스크랩 설정 예시

```yaml
scrape_configs:
  - job_name: "service-viewer-docker"
    scrape_interval: 15s
    static_configs:
      - targets: ["127.0.0.1:8082"]
    metrics_path: "/metrics"
```

---

## API 엔드포인트

### 공용
| Method | Path | 설명 |
|---|---|---|
| GET | `/` | 웹 대시보드 (`DOCKER_ONLY` 모드 반영) |
| GET | `/health` | 헬스체크 (`status`, `app`, `docker_only`) |
| GET | `/metrics` | Prometheus 표준 텍스트 메트릭 (`?allow_simulation=false` 기본) |

### ⚡ systemd API
| Method | Path | 설명 |
|---|---|---|
| GET | `/api/services` | 커스텀/등록 systemd 서비스 목록 및 상태/통계 |
| POST | `/api/services/preview` | Unit 파일 템플릿 미리보기 |
| POST | `/api/services` | 신규 systemd 서비스 생성 및 등록 |
| GET | `/api/services/{name}` | 서비스 상세 및 Unit 파일 내용 조회 |
| PUT | `/api/services/{name}` | Unit 파일 수정 (`daemon-reload` 및 선택적 재시작, 본체 보호) |
| DELETE | `/api/services/{name}` | 서비스 중지·비활성화 및 삭제 (본체 보호) |
| POST | `/api/services/{name}/{action}` | 서비스 제어 (`start`, `stop`, `restart`, `enable`, `disable`, `reload`) |
| GET | `/api/services/{name}/logs` | `journalctl` 로그 조회 (`?lines=100`, 1~1000) |

### 🐳 Docker API
| Method | Path | 설명 |
|---|---|---|
| GET | `/api/docker/status` | Docker 데몬 연결 상태 및 버전 정보 |
| GET | `/api/docker/containers` | 컨테이너 목록·실시간 메트릭·KPI (`?allow_simulation=true`) |
| GET | `/api/docker/containers/{id}` | 컨테이너 Inspect 상세 조회 (민감 Env 자동 마스킹) |
| POST | `/api/docker/containers/{id}/{action}` | 컨테이너 제어 (`start`, `stop`, `restart`, `pause`, `unpause`, 본체 보호) |
| GET | `/api/docker/containers/{id}/logs` | 컨테이너 stdout/stderr 로그 (`?lines=100`, 1~2000) |
| GET | `/api/docker/metrics` | Prometheus 메트릭 엔드포인트 (`/metrics`와 동일) |

---

## 테스트 실행

모든 테스트는 Mock 기반으로 격리되어 호스트 Docker 컨테이너나 systemd 서비스를 변경하지 않습니다:

```bash
cd service-viewer
venv/bin/python3 -m unittest discover -s tests -v
# 또는 pytest 설치 시
pytest -v
```
