#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${DIR}"

HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8081}"
RELOAD_FLAG=""
if [[ "${RELOAD:-false}" =~ ^(1|true|yes|on)$ ]]; then
    RELOAD_FLAG="--reload"
fi

echo "🚀 Starting Repo Manager on http://${HOST}:${PORT} ..."
# shellcheck disable=SC2086
exec python3 -m uvicorn app.main:app --host "${HOST}" --port "${PORT}" ${RELOAD_FLAG}
