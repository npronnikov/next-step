#!/usr/bin/env bash

set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_HOST="${APP_HOST:-127.0.0.1}"
APP_PORT="${APP_PORT:-8000}"
NEXT_STEP_DEMO_MODE="${NEXT_STEP_DEMO_MODE:-1}"
NEXT_STEP_ALLOW_RESET="${NEXT_STEP_ALLOW_RESET:-1}"
PYTHON_BIN="${PROJECT_DIR}/.venv/bin/python"

if [[ ! -x "${PYTHON_BIN}" ]]; then
  echo "Virtual environment not found: ${PYTHON_BIN}" >&2
  echo "Create it and install dependencies from requirements.txt." >&2
  exit 1
fi

if ! [[ "${APP_PORT}" =~ ^[0-9]+$ ]] || (( APP_PORT < 1 || APP_PORT > 65535 )); then
  echo "APP_PORT must be an integer between 1 and 65535." >&2
  exit 1
fi

listener_pids=""
if command -v lsof >/dev/null 2>&1; then
  listener_pids="$(lsof -nP -tiTCP:"${APP_PORT}" -sTCP:LISTEN 2>/dev/null || true)"
fi

for pid in ${listener_pids}; do
  process_cwd="$(lsof -a -p "${pid}" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
  if [[ "${process_cwd}" != "${PROJECT_DIR}" ]]; then
    echo "Port ${APP_PORT} is occupied by PID ${pid} outside this project (${process_cwd:-unknown cwd})." >&2
    echo "Refusing to stop an unrelated process." >&2
    exit 1
  fi
done

if [[ -n "${listener_pids}" ]]; then
  echo "Stopping existing server on port ${APP_PORT}: ${listener_pids//$'\n'/ }"
  kill -TERM ${listener_pids}

  for _ in {1..50}; do
    alive_pids=""
    for pid in ${listener_pids}; do
      if kill -0 "${pid}" 2>/dev/null; then
        alive_pids="${alive_pids}${alive_pids:+ }${pid}"
      fi
    done
    [[ -z "${alive_pids}" ]] && break
    sleep 0.1
  done

  if [[ -n "${alive_pids}" ]]; then
    echo "Server did not stop in time; still running: ${alive_pids}" >&2
    exit 1
  fi
fi

cd "${PROJECT_DIR}"
echo "Starting development server at http://${APP_HOST}:${APP_PORT} (hot reload enabled)"
NEXT_STEP_DEMO_MODE="${NEXT_STEP_DEMO_MODE}" NEXT_STEP_ALLOW_RESET="${NEXT_STEP_ALLOW_RESET}" exec "${PYTHON_BIN}" -m uvicorn main:app \
  --host "${APP_HOST}" \
  --port "${APP_PORT}" \
  --reload \
  --reload-dir "${PROJECT_DIR}" \
  --reload-include '*.py' \
  --reload-include '*.html' \
  --reload-include '*.js' \
  --reload-include '*.css'
