#!/usr/bin/env bash
# VoxPilot one-click installer for Linux and macOS.
#
# From a checkout:
#   bash scripts/install.sh
#
# From the internet (downloads VoxPilot main into ~/.local/share/VoxPilot):
#   curl -fsSL https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/install.sh | bash
#
# Options:
#   --minimal        Skip optional speech runtime packages (faster-whisper, kokoro, piper, edge-tts)
#   --skip-frontend  Reuse an existing frontend/dist build (no Node.js needed)
#   --no-shortcuts   Do not create Desktop / application-menu shortcuts
#   --no-launch      Install only; do not start VoxPilot afterwards
#
# This installer never downloads speech model weights. Model weights are
# installed explicitly later from Settings -> Engines in the VoxPilot UI.

set -euo pipefail

REPO="AMG555/VoxPilot"
MINIMAL=0
SKIP_FRONTEND=0
NO_SHORTCUTS=0
NO_LAUNCH=0

for arg in "$@"; do
  case "$arg" in
    --minimal) MINIMAL=1 ;;
    --skip-frontend) SKIP_FRONTEND=1 ;;
    --no-shortcuts) NO_SHORTCUTS=1 ;;
    --no-launch) NO_LAUNCH=1 ;;
    -h|--help)
      echo "Usage: bash scripts/install.sh [--minimal] [--skip-frontend] [--no-shortcuts] [--no-launch]"
      exit 0
      ;;
    *)
      echo "[VoxPilot] Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

say() { printf '[VoxPilot] %s\n' "$*"; }

SCRIPT_PATH="${BASH_SOURCE[0]:-}"
SCRIPT_DIR=""
if [ -n "$SCRIPT_PATH" ] && [ -f "$SCRIPT_PATH" ]; then
  SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
fi

if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/../backend/pyproject.toml" ]; then
  ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
  say "Using local VoxPilot folder: $ROOT"
else
  # Remote / piped mode: download (or refresh) VoxPilot main from GitHub.
  TARGET="${VOXPILOT_INSTALL_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/VoxPilot}"
  if command -v curl >/dev/null 2>&1 && command -v tar >/dev/null 2>&1; then
    TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/voxpilot-install.XXXXXX")"
    trap 'rm -rf "$TMP_DIR"' EXIT
    say "Downloading VoxPilot from GitHub ($REPO main) ..."
    if ! curl -fsSL "https://github.com/$REPO/archive/refs/heads/main.tar.gz" -o "$TMP_DIR/voxpilot.tar.gz"; then
      echo "[VoxPilot] Could not download VoxPilot from GitHub. Check your internet connection and try again." >&2
      exit 1
    fi
    mkdir -p "$TMP_DIR/src" "$TARGET"
    if ! tar -xzf "$TMP_DIR/voxpilot.tar.gz" -C "$TMP_DIR/src"; then
      echo "[VoxPilot] Could not extract the downloaded VoxPilot archive." >&2
      exit 1
    fi
    if [ ! -f "$TMP_DIR/src/VoxPilot-main/backend/pyproject.toml" ]; then
      echo "[VoxPilot] Downloaded archive did not contain the expected VoxPilot source tree." >&2
      exit 1
    fi
    say "Installing source files into $TARGET ..."
    cp -R "$TMP_DIR/src/VoxPilot-main/." "$TARGET/"
    rm -rf "$TMP_DIR"
    trap - EXIT
  elif command -v git >/dev/null 2>&1; then
    if [ -d "$TARGET/.git" ]; then
      say "Updating VoxPilot in $TARGET ..."
      git -C "$TARGET" pull --ff-only
    else
      mkdir -p "$(dirname "$TARGET")"
      say "Cloning VoxPilot into $TARGET ..."
      git clone --depth 1 "https://github.com/$REPO.git" "$TARGET"
    fi
  else
    echo "[VoxPilot] Need curl+tar or git to download VoxPilot. Install one of them and try again." >&2
    exit 1
  fi
  ROOT="$TARGET"
fi

if [ ! -f "$ROOT/backend/pyproject.toml" ]; then
  echo "[VoxPilot] backend/pyproject.toml not found under $ROOT." >&2
  exit 1
fi

# 1. Configuration file (.env) - never overwrite an existing one.
if [ ! -f "$ROOT/.env" ] && [ -f "$ROOT/.env.example" ]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  say "Created .env from .env.example (edit it later to add an LLM API key or point at Ollama)."
fi
if [ ! -f "$ROOT/.env" ]; then
  echo "[VoxPilot] .env.example is missing under $ROOT; cannot create .env." >&2
  exit 1
fi

# 2. Check Python 3.11+.
say "Checking Python (3.11+ required) ..."
PYTHON=""
for candidate in python3 python3.13 python3.12 python3.11 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
      PYTHON="$candidate"
      break
    fi
  fi
done
if [ -z "$PYTHON" ]; then
  echo "[VoxPilot] Python 3.11 or newer was not found." >&2
  echo "  macOS: install from https://www.python.org/downloads/ or run 'brew install python'." >&2
  echo "  Linux: install python3 (3.11+) with your package manager, then run this installer again." >&2
  exit 1
fi
say "Found $("$PYTHON" --version 2>&1)"

# 3. Create virtual environment.
VENV_DIR="$ROOT/backend/.venv"
VENV_PY="$VENV_DIR/bin/python"
if [ ! -x "$VENV_PY" ]; then
  say "Creating Python virtual environment in backend/.venv ..."
  if ! "$PYTHON" -m venv "$VENV_DIR"; then
    echo "[VoxPilot] Could not create the Python virtual environment." >&2
    echo "  On Debian/Ubuntu you may need: sudo apt install python3-venv" >&2
    exit 1
  fi
fi
if [ ! -x "$VENV_PY" ]; then
  echo "[VoxPilot] Python virtual environment is missing $VENV_PY." >&2
  exit 1
fi

# 4. Install backend dependencies (base + lightweight CPU speech runtime packages).
if [ "$MINIMAL" -eq 1 ]; then
  say "Installing VoxPilot backend (minimal: core packages only) ..."
  "$VENV_PY" -m pip install --disable-pip-version-check -e "$ROOT/backend"
else
  say "Installing VoxPilot backend with local speech runtime packages ..."
  say "(faster-whisper, onnxruntime, kokoro-onnx, piper-tts, edge-tts, soundfile; no model weights are downloaded)"
  if ! "$VENV_PY" -m pip install --disable-pip-version-check -e "$ROOT/backend[speech,edge]"; then
    echo "[VoxPilot] Optional speech runtime packages could not be installed." >&2
    echo "[VoxPilot] Continuing with core backend packages only." >&2
    echo "[VoxPilot] Retry later with: \"$VENV_PY\" -m pip install -e \"$ROOT/backend[speech,edge]\"" >&2
    "$VENV_PY" -m pip install --disable-pip-version-check -e "$ROOT/backend"
  fi
fi

# 5. Build the production web UI (unless skipped or unavailable with an existing build).
DIST_INDEX="$ROOT/frontend/dist/index.html"
if [ "$SKIP_FRONTEND" -eq 1 ]; then
  if [ ! -f "$DIST_INDEX" ]; then
    echo "[VoxPilot] --skip-frontend was given but frontend/dist/index.html does not exist." >&2
    exit 1
  fi
  say "Keeping existing frontend build (frontend/dist)."
else
  NODE_MAJOR=0
  if command -v node >/dev/null 2>&1; then
    NODE_VERSION="$(node -v 2>/dev/null || true)"
    NODE_MAJOR="$(printf '%s' "$NODE_VERSION" | sed 's/^v//' | cut -d. -f1)"
    case "$NODE_MAJOR" in
      ''|*[!0-9]*) NODE_MAJOR=0 ;;
    esac
  fi
  if [ "$NODE_MAJOR" -ge 18 ] && command -v npm >/dev/null 2>&1; then
    say "Building the web UI with Node.js v$NODE_MAJOR ..."
    if [ -f "$ROOT/frontend/package-lock.json" ]; then
      (cd "$ROOT/frontend" && npm ci --no-audit --no-fund && npm run build)
    else
      (cd "$ROOT/frontend" && npm install --no-audit --no-fund && npm run build)
    fi
    if [ ! -f "$DIST_INDEX" ]; then
      echo "[VoxPilot] The web UI build finished but frontend/dist/index.html is missing." >&2
      exit 1
    fi
    say "Built production web UI."
  elif [ -f "$DIST_INDEX" ]; then
    say "Node.js 18+ was not found; reusing the existing frontend/dist build."
  else
    echo "[VoxPilot] Node.js 18 or newer is required to build the web UI (frontend/dist is missing)." >&2
    echo "  Install it from https://nodejs.org/ (LTS) or with your package manager, then run this installer again." >&2
    exit 1
  fi
fi

# 6. Make launchers executable.
chmod +x "$ROOT/scripts/start.sh" "$ROOT/scripts/install.sh" "$ROOT/Start VoxPilot.command" 2>/dev/null || true
if [ -f "$ROOT/Install VoxPilot.command" ]; then
  chmod +x "$ROOT/Install VoxPilot.command" 2>/dev/null || true
fi

# 7. Optional shortcuts (CLI wrapper + desktop/menu launcher).
if [ "$NO_SHORTCUTS" -eq 0 ]; then
  BIN_DIR="${VOXPILOT_BIN_DIR:-$HOME/.local/bin}"
  if mkdir -p "$BIN_DIR" 2>/dev/null; then
    WRAPPER="$BIN_DIR/voxpilot"
    cat > "$WRAPPER" <<EOF
#!/usr/bin/env bash
exec bash "$ROOT/scripts/start.sh" "\$@"
EOF
    chmod +x "$WRAPPER" 2>/dev/null || true
    say "Installed launcher command: $WRAPPER"
  else
    say "Could not create $BIN_DIR; skipping command-line launcher."
  fi

  if [ "$(uname -s)" = "Darwin" ]; then
    DESKTOP_DIR="$HOME/Desktop"
    if mkdir -p "$DESKTOP_DIR" 2>/dev/null; then
      LAUNCHER="$DESKTOP_DIR/VoxPilot.command"
      cat > "$LAUNCHER" <<EOF
#!/usr/bin/env bash
exec bash "$ROOT/scripts/start.sh" "\$@"
EOF
      chmod +x "$LAUNCHER" 2>/dev/null || true
      say "Created Desktop launcher: $LAUNCHER"
    else
      say "Could not create a Desktop launcher; run: bash \"$ROOT/scripts/start.sh\""
    fi
  elif [ "$(uname -s)" = "Linux" ]; then
    APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    DESKTOP_DIR=""
    if command -v xdg-user-dir >/dev/null 2>&1; then
      DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
    fi
    if [ -z "$DESKTOP_DIR" ]; then
      DESKTOP_DIR="$HOME/Desktop"
    fi
    if command -v bash >/dev/null 2>&1 && [ -n "${WRAPPER:-}" ]; then
      mkdir -p "$APPS_DIR" 2>/dev/null || true
      DESKTOP_ENTRY="$APPS_DIR/voxpilot.desktop"
      cat > "$DESKTOP_ENTRY" <<EOF
[Desktop Entry]
Type=Application
Name=VoxPilot
Comment=Experimental self-hosted voice companion
Exec="$WRAPPER"
Terminal=true
Categories=AudioVideo;Audio;
EOF
      chmod +x "$DESKTOP_ENTRY" 2>/dev/null || true
      say "Created application menu entry: $DESKTOP_ENTRY"
      if mkdir -p "$DESKTOP_DIR" 2>/dev/null; then
        cp "$DESKTOP_ENTRY" "$DESKTOP_DIR/VoxPilot.desktop" 2>/dev/null || true
        chmod +x "$DESKTOP_DIR/VoxPilot.desktop" 2>/dev/null || true
        if command -v gio >/dev/null 2>&1; then
          gio set "$DESKTOP_DIR/VoxPilot.desktop" metadata::trusted true >/dev/null 2>&1 || true
        fi
        say "Created Desktop launcher: $DESKTOP_DIR/VoxPilot.desktop"
      fi
    fi
  fi
fi

say "VoxPilot is installed."

if [ "$NO_LAUNCH" -eq 1 ]; then
  echo "[VoxPilot] Start it later with: bash \"$ROOT/scripts/start.sh\" (or the VoxPilot launcher)."
else
  say "Starting VoxPilot (first launch can take a few seconds) ..."
  bash "$ROOT/scripts/start.sh"
fi
