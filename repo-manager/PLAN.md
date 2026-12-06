# Repo Manager — 아키텍처 및 로드맵

## 현재 구현 현황

### 1. Branch Migration & Sync 대시보드 (메인 웹 UI)
- [x] `from-repo from-branch to-repo to-branch` 배치 입력 및 파일 업로드/드래그 앤 드롭
- [x] `POST /api/dry-run` 사전 검증 (`repo-scope` 병렬 검증 클라이언트 + 내장 Mock 시뮬레이터)
- [x] `POST /api/execute` Jenkins `buildWithParameters` 트리거 (서버 설정 기반 인증·경로 검증)
- [x] `data/history/exec-*.json` 원자적 실행 이력 저장, 재수행(Rerun), 삭제 UI 및 API
- [x] 레이어 분리 (`app/schemas`, `app/services`, `app/repositories`, `app/api`) 및 단위/ASGI 테스트

### 2. Gerrit / GitHub 메타데이터 동기화 API (백엔드 API)
- [x] `GerritSyncHTTP` / `GerritSyncSSH` (`httpx` 타임아웃, SSH 호스트 키 검증·인자 이스케이프·연결 재사용)
- [x] `GitHubSync` (`httpx` 통합 페이지네이션, 중복 레포 제거)
- [x] SQLite WAL 모드 + `PRAGMA foreign_keys=ON` + `CASCADE` 삭제 및 실패 시 롤백
- [x] APScheduler 주기 동기화 (`max_instances=1`, 동시 실행 락, 종료 시 정상 shutdown)
- [x] 메타데이터 REST API (`/api/sources`, `/api/repositories`, `/api/inheritance`, `/api/stats`, `/api/sync`)

## 향후 계획 (Backlog)
- [ ] 웹 UI에 레포지토리 탐색기 / Gerrit 권한 상속 트리 탭 통합
- [ ] 인증/권한 계층(SSO 또는 API Key) 및 감사 로그 연동
- [ ] Infisical 기반 Jenkins 토큰 및 Gerrit/GitHub 자격증명 런타임 주입 연동
