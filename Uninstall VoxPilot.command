#!/usr/bin/env bash
# Double-click uninstaller for macOS (also works on Linux when run with bash).
# Pass --purge-data to also delete local data and .env.
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"
if ! bash "$ROOT/scripts/uninstall.sh" "$@"; then
  echo
  echo "[VoxPilot] Uninstall did not complete. Read the error above."
  read -r -p "Press Enter to close..." _ || true
  exit 1
fi
if [ -t 0 ]; then
  echo
  read -r -p "Press Enter to close..." _ || true
fi
