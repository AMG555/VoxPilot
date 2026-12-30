#!/usr/bin/env bash
# Double-click installer for macOS (also works on Linux when run with bash).
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"
if ! bash "$ROOT/scripts/install.sh" "$@"; then
  echo
  echo "[VoxPilot] Installation did not complete. Read the error above."
  read -r -p "Press Enter to close..." _ || true
  exit 1
fi
