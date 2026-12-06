# Jenkins Docker Setup

Jenkins LTS(`2.541.3-lts-jdk17`)를 Docker로 구성하고, **122개 플러그인(의존성 포함) 버전을 고정**하여 언제 빌드해도 동일한 재현 가능한 CI/CD 환경을 제공하는 프로젝트입니다.

---

## 빠른 시작

### 빌드 및 시작

```bash
cd jenkins
docker compose up -d --build
```

- **Jenkins UI**: http://localhost:9090 (기본 바인딩: `127.0.0.1`, 외부 공개 시 `BIND_HOST=0.0.0.0`)
- **데이터 저장 경로**: `${JENKINS_HOME_DIR:-~/jenkins_backup}`
  > `sudo docker compose`로 실행하면 `${HOME}`이 `/root`로 해석될 수 있으므로, 명시적으로 `JENKINS_HOME_DIR=/home/<user>/jenkins_backup`을 지정하거나 `docker` 그룹 권한으로 실행하세요.

초기 비밀번호 확인:

```bash
docker exec jenkins cat /var/jenkins_home/secrets/initialAdminPassword
```

---

## 구성 파일

| 파일 | 설명 |
|---|---|
| `Dockerfile` | Jenkins `2.541.3-lts-jdk17` 베이스 이미지, Python3/venv/gosu 및 플러그인 설치 |
| `entrypoint.sh` | `/usr/bin/tini --` 하에서 필요 시에만 `/var/jenkins_home` 소유권 보정 후 `gosu jenkins`로 전환 |
| `plugins.txt` | 의존성이 해결된 버전 고정 플러그인 목록 (총 122개, `이름:버전`) |
| `scripts/lock-plugins.sh` | 빌드된 이미지에서 설치된 플러그인 버전을 안전하게 추출하여 `plugins.txt` 생성 |
| `docker-compose.yml` | 이미지 태그, 포트 바인딩, 볼륨, `JAVA_OPTS`, 헬스 체크 설정 |
| `scripts/lock-plugins.sh` | 빌드된 이미지에서 전체 플러그인 버전 목록(`plugins.txt`)을 추출하는 헬퍼 스크립트 |
| `.dockerignore` | 불필요한 문서/설정 파일의 빌드 컨텍스트 포함 방지 |
| `PLAN.md` | 아키텍처, 의사결정 기록 및 향후 로드맵 |

---

## 환경 변수

| 변수 | 기본값 | 설명 |
|---|---|---|
| `BIND_HOST` | `127.0.0.1` | 호스트 바인딩 IP (외부 접근 허용 시 `0.0.0.0`) |
| `JENKINS_PORT` | `9090` | 호스트 웹 UI 포트 |
| `JENKINS_AGENT_PORT` | `50000` | JNLP Agent 연결 포트 |
| `JENKINS_HOME_DIR` | `${HOME}/jenkins_backup` | 영구 데이터 볼륨 경로 |
| `JAVA_OPTS` | `-Xms512m -Xmx2048m -Djava.awt.headless=true` | JVM 힙 메모리 및 실행 옵션 |

---

## 운영 명령어

```bash
# 중지 / 재시작 / 상태 / 실시간 로그
docker compose down
docker compose restart
docker compose ps
docker compose logs -f

# Jenkins 컨테이너 쉘 접속 (jenkins 계정)
docker exec -it --user jenkins jenkins bash

# 이미지 재빌드 및 컨테이너 재생성
docker compose up -d --build

# 캐시 무시 강제 재빌드 (apt 패키지 최신화 또는 미고정 플러그인 갱신 시)
docker compose build --no-cache
```

---

## 플러그인 버전 고정 방법 (수동)

Jenkins 플러그인은 의존성이 복잡하여 개별 버전을 수동 지정하면 충돌이 발생할 수 있습니다.
아래 절차로 의존성이 해결된 전체 플러그인 목록을 안전하게 고정할 수 있습니다.

### Step 1: 설치할 직접 플러그인 목록 작성

원하는 최상위 플러그인 이름만 버전 없이 `plugins.txt`에 나열합니다.

```text
github
ansible
workflow-aggregator
dark-theme
```

### Step 2: Jenkins LTS 베이스 이미지 태그 확인 및 고정

```bash
curl -s "https://hub.docker.com/v2/repositories/jenkins/jenkins/tags/?page_size=10&name=lts-jdk17" \
  | python3 -c "
import json, sys
data = json.load(sys.stdin)
for t in data['results']:
    print(t['name'], t['last_updated'])
"
```

확인한 정확한 JDK 태그(예: `2.541.3-lts-jdk17`)를 `Dockerfile`과 `docker-compose.yml`에 고정합니다:

```dockerfile
FROM jenkins/jenkins:2.541.3-lts-jdk17
```

### Step 3: 빌드 및 설치된 전체 플러그인 버전 추출

```bash
docker compose build --no-cache
./scripts/lock-plugins.sh
```

### Step 4: 고정된 목록으로 재빌드 및 검증

```bash
docker compose build
```

> **`--no-cache` 옵션 참고:**
> Docker는 `COPY plugins.txt` 단계에서 파일 내용 해시를 비교하므로 `plugins.txt`가 변경되면 자동으로 해당 레이어 이후를 다시 빌드합니다.
> 반면 `plugins.txt` 내용이 그대로인데 버전 미지정 플러그인의 최신 버전을 다시 받거나, `apt-get update` 패키지를 새로 갱신하고 싶을 때 `--no-cache`를 사용하세요.

---

## 보안 취약 플러그인 교체 이력

아래 플러그인은 보안 취약점이 미해결 상태로 방치되어 안전한 대안으로 교체하였습니다.

| 제거된 플러그인 | 사유 | 대안 플러그인 |
|---|---|---|
| `ssh` | CSRF, 권한 검증 누락 (SECURITY-2093, 2315). 미유지보수. | `ssh-steps` |
| `extended-choice-parameter` | XSS, SSRF 등 4건 미해결. 공식 EOL. | `uno-choice` (Active Choices) |
| `ghprb` | CSRF, 권한 검증 누락 (SECURITY-2789). 장기 미유지보수. | `github-branch-source` |

> 참고: 레거시 플러그인(`discard-old-build`, `summary_report`)은 향후 업그레이드 시 유지보수 상태를 주기적으로 점검하고 필요 시 내장 `buildDiscarder` 등으로 전환하는 것을 권장합니다.

### 플러그인 사용법 차이

**`ssh` -> `ssh-steps`** (운영 환경에서는 `allowAnyHosts: true` 대신 `knownHosts` 검증 사용 권장)

```groovy
def remote = [
    name: 'server',
    host: '192.168.1.100',
    user: 'deploy',
    knownHosts: '/var/jenkins_home/.ssh/known_hosts' // 호스트 키 검증 활성화 (MITM 방지)
]
withCredentials([sshUserPrivateKey(credentialsId: 'ssh-key', keyFileVariable: 'key')]) {
    remote.identityFile = key
    sshCommand remote: remote, command: 'ls -la'
    sshPut remote: remote, from: 'build.tar.gz', into: '/opt/deploy/'
}
```

**`extended-choice-parameter` -> `uno-choice` (Active Choices)**

```groovy
properties([
    parameters([
        [$class: 'ChoiceParameter',
         name: 'ENVIRONMENT',
         choiceType: 'PT_SINGLE_SELECT',
         script: [$class: 'GroovyScript',
                  script: [script: "return ['dev', 'staging', 'prod']"]]]
    ])
])
```

**`ghprb` -> `github-branch-source`**

Multibranch Pipeline Job을 생성하고 Branch Source에서 GitHub을 선택하면 `Jenkinsfile` 기반으로 PR 자동 감지 및 빌드가 동작합니다.

---

## Jenkins 업그레이드 절차

1. `Dockerfile`의 `FROM` 태그 및 `docker-compose.yml`의 `image:` 태그를 새 LTS(`-jdk17` 또는 `-jdk21`) 버전으로 변경
2. 직접 사용하는 최상위 플러그인 목록만 버전 없이 `plugins.txt`에 작성 (기존 122개 전이 의존성을 모두 유지하면 불필요한 구버전 의존성이 고착될 수 있음)
3. 위의 Step 3~4를 수행하여 의존성이 재해결된 새 `plugins.txt`로 고정
