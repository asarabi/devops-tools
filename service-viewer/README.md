# Service Viewer

내가 등록한 systemd 커스텀 서비스 및 **Docker 컨테이너 전용 통합 웹 관리 대시보드**입니다.  
Cockpit의 복잡한 400여 개 OS 시스템 서비스 대신, **오직 내가 등록한 서비스 및 도커 컨테이너만 직관적인 카드 뷰로 모니터링하고 프로메테우스(Prometheus) 스타일의 실시간 메트릭 조회 / 제어 / 실시간 로그를 관리**할 수 있습니다.

---

## 주요 기능

### 1. ⚡ systemd 커스텀 서비스 관리
- **내 등록 서비스 목록**:
  - 사용자 등록 서비스 및 `/etc/systemd/system/`, `~/.config/systemd/user/` 단위 파일 자동 감지
  - 실시간 상태 배지 (Running 🟢, Stopped ⚪, Failed 🔴, Enabled ⚡)
  - PID, 메모리 점유율, 실행 계정(User), 시작 시각 표시
- **원클릭 제어**:
  - 시작(Start), 중지(Stop), 재시작(Restart)
  - 부팅 시 자동실행 토글 (Enable / Disable)
- **Unit 파일 직접 편집기**:
  - 기존 서비스의 `.service` 파일을 웹 에디터로 조회 및 수정
  - 저장 시 `systemctl daemon-reload` 및 자동 서비스 재시작 지원
- **실시간 로그 뷰어**:
  - `journalctl -u <service> -n 100` 스트리밍 및 실시간 자동 새로고침 모니터링

### 2. 🐳 Docker 컨테이너 & Prometheus 스타일 메트릭
- **컨테이너 목록 및 상태**:
  - 배포된 전체 Docker 컨테이너 자동 감지 (Running, Exited, Paused)
  - 포트 바인딩, 이미지 태그, 실행 커맨드 표시
- **프로메테우스 스타일 실시간 메트릭 게이지**:
  - ⚡ **실시간 CPU %**: cAdvisor/Prometheus 공식 기반 계산 및 시각적 진행바
  - 🧠 **실시간 메모리 % / 사용량 / 제한**: 캐시 제외 실제 메모리 사용량 표시
  - 🌐 **네트워크 I/O**: 실시간 수신(Rx) / 송신(Tx) 누적 트래픽 표시
  - 💾 **디스크 블록 I/O**: 실시간 읽기(Read) / 쓰기(Write) 트래픽 표시
- **컨테이너 생명주기 원클릭 제어**:
  - 시작(Start), 중지(Stop), 재시작(Restart), 일시중지(Pause), 재개(Unpause)
- **컨테이너 실시간 로그 & Inspect 상세 모달**:
  - `docker logs` 실시간 스트리밍 (50~500줄 선택, 자동 새로고침, 원클릭 복사)
  - 네트워크 IP, 게이트웨이, 마운트/볼륨 목록, 환경 변수(Env) 한눈에 확인
- **📊 표준 Prometheus Exporter 지원 (`/metrics`)**:
  - 별도 cAdvisor 설치 없이도 외부 Prometheus 서버가 Service Viewer의 `/metrics` 엔드포인트를 직접 스크랩 가능

---

## 빠른 시작

### 1. 일반 사용자 모드 실행 (상태 및 실시간 로그 조회)

```bash
cd service-viewer

# 의존성 설치
pip install -r requirements.txt

# 실행 (기본 포트: 8082)
python3 run.py
```

- 웹 대시보드: **http://localhost:8082**
- Prometheus 메트릭: **http://localhost:8082/metrics**

### 2. 관리자(ROOT) 모드 직접 실행 (모든 제어 및 파일 수정 권한)

```bash
cd service-viewer
./run.sh
# 또는
sudo python3 run.py
```

### 3. systemd 영구 데몬으로 등록 (권장 🌟)

서버 부팅 시 자동으로 백그라운드에서 상시 실행되도록 systemd 서비스로 등록합니다:

```bash
cd service-viewer
./install-service.sh
```

- **서비스 관리 명령어**:
  ```bash
  sudo systemctl status service-viewer    # 상태 확인
  sudo systemctl restart service-viewer   # 재시작
  sudo systemctl stop service-viewer      # 중지
  journalctl -u service-viewer -f         # 실시간 로그 확인
  ```

---

## API 엔드포인트

### ⚡ systemd API
| Method | Path | 설명 |
|---|---|---|
| GET | `/api/services` | 등록된 커스텀 서비스 목록 및 실시간 상태/통계 조회 |
| POST | `/api/services/preview` | 폼 입력 기반 systemd unit 템플릿 실시간 미리보기 |
| POST | `/api/services` | 신규 systemd 서비스 생성 및 데몬 리로드 |
| GET | `/api/services/{name}` | 특정 서비스 상세 및 Unit 파일 내용 조회 |
| PUT | `/api/services/{name}` | Unit 파일 수정 및 반영 (daemon-reload) |
| DELETE | `/api/services/{name}` | 서비스 중지, disable 및 Unit 파일 삭제 |
| POST | `/api/services/{name}/{action}` | 서비스 제어 (`start`, `stop`, `restart`, `enable`, `disable`) |
| GET | `/api/services/{name}/logs` | 실시간 `journalctl` 로그 조회 |

### 🐳 Docker API & 📊 Prometheus Exporter
| Method | Path | 설명 |
|---|---|---|
| GET | `/api/docker/status` | Docker 데몬 연결 상태 및 버전 확인 |
| GET | `/api/docker/containers` | 전체 컨테이너 목록 및 실시간 Prometheus 메트릭/KPI 조회 |
| GET | `/api/docker/containers/{id}` | 특정 컨테이너 상세 정보(Inspect, 네트워크, 마운트, 환경변수) 조회 |
| POST | `/api/docker/containers/{id}/{action}` | 컨테이너 제어 (`start`, `stop`, `restart`, `pause`, `unpause`) |
| GET | `/api/docker/containers/{id}/logs` | 컨테이너 실시간 stdout/stderr 로그 스트리밍 |
| GET | `/metrics` 또는 `/api/docker/metrics` | **Prometheus 표준 텍스트 포맷 메트릭 스크랩 엔드포인트** |
