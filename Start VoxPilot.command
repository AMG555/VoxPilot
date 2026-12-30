#!/usr/bin/env bash
# Double-click launcher for macOS (also works on Linux when run with bash).
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"
exec bash "$ROOT/scripts/start.sh" "$@"
