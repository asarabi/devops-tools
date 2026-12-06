# Jenkins Docker Setup - Plan

## 목적

Jenkins를 Docker 기반으로 구성하여 재현 가능한 CI/CD 환경을 제공한다.
플러그인 및 베이스 이미지 버전을 고정하여 언제 빌드해도 동일한 결과를 보장한다.

## 현재 상태

- [x] Jenkins LTS 버전 및 JDK 태그 고정 (`2.541.3-lts-jdk17`)
- [x] 플러그인 122개 버전 고정 (의존성 포함)
- [x] 보안 취약 플러그인 3개 대안 교체 (`ssh`, `extended-choice-parameter`, `ghprb`)
- [x] Docker Compose 구성 (포트 9090, `~/jenkins_backup` 마운트, `JAVA_OPTS` 메모리 제한, 헬스 체크)
- [x] `tini` PID 1 시그널 전달 복구 + 조건부 볼륨 소유권 보정 및 `gosu jenkins` 권한 강등 (`entrypoint.sh`)
- [x] README 및 운영 절차 문서화

## 아키텍처

```text
Host (Ubuntu 22.04 / 24.04)
├── ~/jenkins_backup/                # Jenkins 데이터 (영구 저장)
└── docker
    └── jenkins (127.0.0.1:9090:8080) # Jenkins 2.541.3-lts-jdk17 (tini -> gosu jenkins)
        ├── 50000                    # Agent 연결 포트
        └── plugins (122개)          # 버전 고정된 플러그인
```

## 향후 계획

### 단기

- [ ] Jenkins Configuration as Code (JCasC) 도입 (`jenkins.yaml`)
- [ ] Seed Job 구성 (Job DSL 플러그인으로 Job 코드화)
- [ ] 직접 플러그인 목록(`plugins.in`)과 잠금 파일(`plugins.txt`) 분리 스크립트 추가

### 중기

- [ ] Docker 기반 빌드 Agent 추가
- [ ] `~/jenkins_backup` 주기적 백업/복원 스크립트 작성
- [ ] Nginx / Caddy HTTPS 리버스 프록시 연동

### 장기

- [ ] Jenkins LTS 업그레이드 및 플러그인 호환성 검증 자동화
- [ ] Prometheus 메트릭 플러그인 + Grafana 모니터링 연동

## 의사결정 기록

| 날짜 | 결정 | 사유 |
|---|---|---|
| 2026-04-06 | Jenkins LTS `2.541.3-lts-jdk17` 고정 | 최신 LTS 및 JDK 버전 명시로 재현성 확보 |
| 2026-04-06 | `ssh` → `ssh-steps` 교체 | SECURITY-2093, 2315 미해결, 미유지보수 |
| 2026-04-06 | `extended-choice-parameter` → `uno-choice` 교체 | 공식 EOL, XSS/SSRF 4건 미해결 |
| 2026-04-06 | `ghprb` → `github-branch-source` 교체 | SECURITY-2789 미해결, 장기 미유지보수 |
| 2026-12-06 | `tini` + `entrypoint.sh` (`gosu`) 전환 | 기존 `bash -c "chown -R && exec su"` 방식의 PID 1 `SIGTERM` 누락 및 매 재시작 전체 `chown` 지연 문제 해결 |
