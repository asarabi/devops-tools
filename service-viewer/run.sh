#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${DIR}"

PYTHON_BIN="python3"
if [ -x "${DIR}/venv/bin/python3" ]; then
    PYTHON_BIN="${DIR}/venv/bin/python3"
fi

exec sudo -E "${PYTHON_BIN}" "${DIR}/run.py"
