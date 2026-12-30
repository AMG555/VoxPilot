#!/usr/bin/env bash
# VoxPilot launcher for Linux and macOS.
# Starts the local backend (which also serves the built web UI) and opens it in your browser.
# Usage: bash scripts/start.sh [--no-browser]

set -euo pipefail

SCRIPT_PATH="${BASH_SOURCE[0]:-}"
if [ -n "$SCRIPT_PATH" ] && [ -f "$SCRIPT_PATH" ]; then
  ROOT="$(cd "$(dirname "$SCRIPT_PATH")/.." && pwd)"
elif [ -f "./scripts/start.sh" ]; then
  ROOT="$(pwd)"
else
  echo "[VoxPilot] Cannot locate VoxPilot folder." >&2
  exit 1
fi

NO_BROWSER="${VOXPILOT_NO_BROWSER:-0}"
if [ "${1:-}" = "--no-browser" ]; then
  NO_BROWSER=1
fi

# Load root .env into the process environment without overriding already-set variables.
ENV_FILE="$ROOT/.env"
if [ -f "$ENV_FILE" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in
      ''|'#'*) continue ;;
    esac
    case "$line" in
      *=*) ;;
      *) continue ;;
    esac
    key="${line%%=*}"
    val="${line#*=}"
    key="$(printf '%s' "$key" | tr -d '[:space:]')"
    case "$key" in
      ''|*[!A-Za-z0-9_]*) continue ;;
    esac
    case "$key" in
      [0-9]*) continue ;;
    esac
    # Strip matching surrounding quotes (values in .env use KEY=value without spaces).
    val="${val%\"}"; val="${val#\"}"
    val="${val%\'}"; val="${val#\'}"
    if [ -z "${!key:-}" ]; then
      export "$key=$val"
    fi
  done < "$ENV_FILE"
fi

HOST_ADDR="${VOXPILOT_HOST:-127.0.0.1}"
PORT="${VOXPILOT_PORT:-8000}"

PROBE_HOST="$HOST_ADDR"
case "$HOST_ADDR" in
  0.0.0.0|::|"[::]") PROBE_HOST="127.0.0.1" ;;
esac
URL="http://${PROBE_HOST}:${PORT}"
HEALTH_URL="${URL}/api/system/health"

VENV_PY="$ROOT/backend/.venv/bin/python"
if [ ! -x "$VENV_PY" ]; then
  echo "[VoxPilot] Python environment not found at backend/.venv. Run the installer first (bash scripts/install.sh)." >&2
  exit 1
fi
if [ ! -f "$ROOT/frontend/dist/index.html" ]; then
  echo "[VoxPilot] Built web UI not found at frontend/dist. Run the installer first (bash scripts/install.sh)." >&2
  exit 1
fi

open_browser() {
  if [ "$NO_BROWSER" = "1" ]; then
    return 0
  fi
  if [ "$(uname -s)" = "Darwin" ] && command -v open >/dev/null 2>&1; then
    open "$URL" >/dev/null 2>&1 || true
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL" >/dev/null 2>&1 || true
  elif [ -n "${BROWSER:-}" ]; then
    "$BROWSER" "$URL" >/dev/null 2>&1 || true
  else
    echo "[VoxPilot] Open $URL in your browser."
  fi
}

if curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
  echo "[VoxPilot] VoxPilot is already running at $URL"
  open_browser
  exit 0
fi

# Detect a non-VoxPilot listener on the same port before starting uvicorn.
if "$VENV_PY" -c 'import socket, sys
s = socket.socket()
s.settimeout(0.6)
try:
    rc = s.connect_ex((sys.argv[1], int(sys.argv[2])))
finally:
    s.close()
raise SystemExit(0 if rc == 0 else 1)' "$PROBE_HOST" "$PORT"; then
  echo "[VoxPilot] Port $PORT is already in use by another program. Set VOXPILOT_PORT in .env to a free port and try again." >&2
  exit 1
fi

OPENER_PID=""
if [ "$NO_BROWSER" != "1" ]; then
  (
    i=0
    while [ "$i" -lt 120 ]; do
      if curl -fsS --max-time 1 "$HEALTH_URL" >/dev/null 2>&1; then
        open_browser
        exit 0
      fi
      i=$((i + 1))
      sleep 0.5
    done
  ) &
  OPENER_PID=$!
fi

echo "[VoxPilot] Starting VoxPilot at $URL (press Ctrl+C to stop) ..."
cd "$ROOT/backend"
set +e
"$VENV_PY" -m uvicorn app.main:app --host "$HOST_ADDR" --port "$PORT"
STATUS=$?
set -e
if [ -n "$OPENER_PID" ]; then
  kill "$OPENER_PID" 2>/dev/null || true
fi
exit "$STATUS"
