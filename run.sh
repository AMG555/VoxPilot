#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [[ ! -f ".env" && -f ".env.example" ]]; then
  cp .env.example .env
  echo "[VoxPilot] Created .env from .env.example"
fi

VENV_PY="$ROOT/backend/.venv/bin/python"
if [[ ! -x "$VENV_PY" ]]; then
  python3 -m venv "$ROOT/backend/.venv"
  "$VENV_PY" -m pip install --upgrade pip
  "$VENV_PY" -m pip install -e "$ROOT/backend[dev]"
fi

if [[ ! -d "$ROOT/frontend/node_modules" ]]; then
  (cd "$ROOT/frontend" && npm install)
fi

"$VENV_PY" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --app-dir "$ROOT/backend" &
BACKEND_PID=$!
trap 'kill "$BACKEND_PID" 2>/dev/null || true' EXIT

(cd "$ROOT/frontend" && npm run dev)
