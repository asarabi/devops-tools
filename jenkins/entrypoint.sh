#!/usr/bin/env bash
# ==============================================================================
# Jenkins Container Entrypoint (runs under /usr/bin/tini -- as PID 1 child)
#
# - /var/jenkins_home 소유자가 jenkins(UID 1000)가 아닐 때만 소유권 보정
#   (매 재시작마다 대규모 백업 디렉토리에 불필요한 chown -R 수행 방지)
# - gosu로 jenkins 유저 전환 후 exec로 SIGTERM 시그널을 Jenkins JVM에 직접 전달
# ==============================================================================
set -euo pipefail

JENKINS_HOME_DIR="${JENKINS_HOME:-/var/jenkins_home}"

if [ "$(id -u)" = "0" ]; then
    # 최상위 디렉토리 소유자가 jenkins(1000:1000)가 아닐 때만 보정
    if [ -d "${JENKINS_HOME_DIR}" ]; then
        current_uid="$(stat -c '%u' "${JENKINS_HOME_DIR}")"
        current_gid="$(stat -c '%g' "${JENKINS_HOME_DIR}")"
        target_uid="$(id -u jenkins)"
        target_gid="$(id -g jenkins)"
        if [ "${current_uid}" != "${target_uid}" ] || [ "${current_gid}" != "${target_gid}" ]; then
            echo "[entrypoint] Fixing ownership of ${JENKINS_HOME_DIR} (${current_uid}:${current_gid} -> ${target_uid}:${target_gid})"
            chown -R jenkins:jenkins "${JENKINS_HOME_DIR}"
        fi
    fi
    exec gosu jenkins /usr/local/bin/jenkins.sh "$@"
fi

exec /usr/local/bin/jenkins.sh "$@"
