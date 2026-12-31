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
#   --minimal          Skip optional speech runtime packages (faster-whisper, kokoro, piper, edge-tts)
#   --skip-frontend    Reuse an existing frontend/dist build (no Node.js needed)
#   --no-shortcuts     Do not create Desktop / application-menu shortcuts
#   --no-launch        Install only; do not start VoxPilot afterwards
#   --install-prereqs  Try to install missing Python 3.11+ or Node.js 18+ with brew/apt/dnf/pacman
#   --no-prompt        Never ask before installing prerequisites (fail with manual instructions)
#
# When Python or Node.js is missing in an interactive terminal, the installer asks
# before using the system package manager (Linux may prompt for sudo; macOS uses
# Homebrew when present). Pass --install-prereqs to opt in up front or --no-prompt
# for unattended runs.
#
# This installer never downloads speech model weights. Model weights are
# installed explicitly later from Settings -> Engines in the VoxPilot UI.

set -euo pipefail

REPO="AMG555/VoxPilot"
MINIMAL=0
SKIP_FRONTEND=0
NO_SHORTCUTS=0
NO_LAUNCH=0
INSTALL_PREREQS=0
NO_PROMPT=0
REMOTE_INSTALL=0

for arg in "$@"; do
  case "$arg" in
    --minimal) MINIMAL=1 ;;
    --skip-frontend) SKIP_FRONTEND=1 ;;
    --no-shortcuts) NO_SHORTCUTS=1 ;;
    --no-launch) NO_LAUNCH=1 ;;
    --install-prereqs) INSTALL_PREREQS=1 ;;
    --no-prompt) NO_PROMPT=1 ;;
    -h|--help)
      echo "Usage: bash scripts/install.sh [--minimal] [--skip-frontend] [--no-shortcuts] [--no-launch] [--install-prereqs] [--no-prompt]"
      exit 0
      ;;
    *)
      echo "[VoxPilot] Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

say() { printf '[VoxPilot] %s\n' "$*"; }

# Include common Homebrew / local tool locations even when the current shell PATH is stale.
for tool_dir in /opt/homebrew/bin /opt/homebrew/opt/python@3.13/bin /opt/homebrew/opt/python@3.12/bin /usr/local/bin /usr/local/opt/python@3.13/bin /usr/local/opt/python@3.12/bin "$HOME/.local/bin"; do
  case ":$PATH:" in
    *":$tool_dir:"*) ;;
    *)
      if [ -d "$tool_dir" ]; then
        PATH="$tool_dir:$PATH"
      fi
      ;;
  esac
done
export PATH

find_python() {
  local candidate
  for candidate in python3.13 python3.12 python3.11 python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
      if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
        printf '%s' "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

detect_node_major() {
  local node_bin="" version major
  node_bin="$(command -v node 2>/dev/null || true)"
  if [ -z "$node_bin" ]; then
    local candidate
    for candidate in /opt/homebrew/bin/node /usr/local/bin/node "$HOME/.local/bin/node"; do
      if [ -x "$candidate" ]; then
        node_bin="$candidate"
        break
      fi
    done
  fi
  if [ -z "$node_bin" ]; then
    printf '0'
    return 0
  fi
  version="$("$node_bin" -v 2>/dev/null || true)"
  major="$(printf '%s' "$version" | sed 's/^v//' | cut -d. -f1)"
  case "$major" in
    ''|*[!0-9]*) major=0 ;;
  esac
  printf '%s' "$major"
}

confirm_prereq() {
  local label="$1" answer
  if [ "$INSTALL_PREREQS" -eq 1 ]; then
    return 0
  fi
  if [ "$NO_PROMPT" -eq 1 ] || [ -n "${CI:-}" ]; then
    return 1
  fi
  if [ ! -t 0 ]; then
    return 1
  fi
  printf '[VoxPilot] %s is required. Try to install it automatically now? [Y/n] ' "$label"
  if ! read -r answer; then
    return 1
  fi
  case "$answer" in
    ''|y|Y|yes|YES|Yes) return 0 ;;
    *) return 1 ;;
  esac
}

run_as_root() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
    return $?
  fi
  if command -v sudo >/dev/null 2>&1; then
    sudo "$@"
    return $?
  fi
  echo "[VoxPilot] Administrator rights (root or sudo) are required to install system packages." >&2
  return 1
}

install_python_prereq() {
  if [ "$(uname -s)" = "Darwin" ]; then
    if command -v brew >/dev/null 2>&1; then
      local brew_status=0 brew_prefix=""
      say "Installing Python 3.13 with Homebrew (this can take a few minutes) ..."
      brew install python@3.13 || brew_status=$?
      brew_prefix="$(brew --prefix python@3.13 2>/dev/null || true)"
      if [ -n "$brew_prefix" ] && [ -d "$brew_prefix/bin" ]; then
        case ":$PATH:" in
          *":$brew_prefix/bin:"*) ;;
          *) PATH="$brew_prefix/bin:$PATH"; export PATH ;;
        esac
      fi
      return "$brew_status"
    fi
    echo "[VoxPilot] Homebrew was not found; install it from https://brew.sh/ or install Python from https://www.python.org/downloads/." >&2
    return 1
  fi
  if command -v apt-get >/dev/null 2>&1; then
    say "Installing Python 3 with apt-get (sudo may ask for your password) ..."
    run_as_root apt-get update && run_as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv python3-pip
    return $?
  elif command -v dnf >/dev/null 2>&1; then
    say "Installing Python 3 with dnf (sudo may ask for your password) ..."
    run_as_root dnf install -y python3 python3-pip
    return $?
  elif command -v pacman >/dev/null 2>&1; then
    say "Installing Python with pacman (sudo may ask for your password) ..."
    run_as_root pacman -Sy --noconfirm python
    return $?
  elif command -v zypper >/dev/null 2>&1; then
    say "Installing Python 3 with zypper (sudo may ask for your password) ..."
    run_as_root zypper --non-interactive install python3 python3-pip
    return $?
  fi
  echo "[VoxPilot] No supported package manager (apt-get, dnf, pacman, zypper) was found." >&2
  return 1
}

install_node_prereq() {
  if [ "$(uname -s)" = "Darwin" ]; then
    if command -v brew >/dev/null 2>&1; then
      say "Installing Node.js LTS with Homebrew (this can take a few minutes) ..."
      brew install node
      return $?
    fi
    echo "[VoxPilot] Homebrew was not found; install it from https://brew.sh/ or install Node.js LTS from https://nodejs.org/." >&2
    return 1
  fi
  if command -v apt-get >/dev/null 2>&1; then
    say "Installing Node.js and npm with apt-get (sudo may ask for your password) ..."
    run_as_root apt-get update && run_as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y nodejs npm
    return $?
  elif command -v dnf >/dev/null 2>&1; then
    say "Installing Node.js and npm with dnf (sudo may ask for your password) ..."
    run_as_root dnf install -y nodejs npm
    return $?
  elif command -v pacman >/dev/null 2>&1; then
    say "Installing Node.js and npm with pacman (sudo may ask for your password) ..."
    run_as_root pacman -Sy --noconfirm nodejs npm
    return $?
  elif command -v zypper >/dev/null 2>&1; then
    say "Installing Node.js and npm with zypper (sudo may ask for your password) ..."
    run_as_root zypper --non-interactive install nodejs npm
    return $?
  fi
  echo "[VoxPilot] No supported package manager (apt-get, dnf, pacman, zypper) was found." >&2
  return 1
}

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
  REMOTE_INSTALL=1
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
if [ "$REMOTE_INSTALL" -eq 1 ]; then
  : > "$ROOT/.voxpilot-remote-install"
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

# 2. Check Python 3.11+ (offer a package-manager install when missing).
say "Checking Python (3.11+ required) ..."
PYTHON="$(find_python || true)"
PYTHON_INSTALL_ATTEMPTED=0
if [ -z "$PYTHON" ]; then
  if confirm_prereq "Python 3.11+"; then
    PYTHON_INSTALL_ATTEMPTED=1
    if ! install_python_prereq; then
      echo "[VoxPilot] Automatic Python installation was not available or failed." >&2
    fi
    hash -r 2>/dev/null || true
    PYTHON="$(find_python || true)"
  fi
fi
if [ -z "$PYTHON" ]; then
  echo "[VoxPilot] Python 3.11 or newer was not found." >&2
  if [ "$PYTHON_INSTALL_ATTEMPTED" -eq 1 ]; then
    echo "  Automatic installation did not provide Python 3.11+; install it manually and run this installer again." >&2
  fi
  echo "  macOS: install Python 3.11+ from https://www.python.org/downloads/ or run 'brew install python@3.13'." >&2
  echo "  Linux: install Python 3.11+ with your package manager (for example 'sudo apt install python3 python3-venv')." >&2
  echo "  Or pass --install-prereqs to try automatic installation." >&2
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
  NODE_MAJOR="$(detect_node_major)"
  NODE_INSTALL_ATTEMPTED=0
  if { [ "$NODE_MAJOR" -lt 18 ] || ! command -v npm >/dev/null 2>&1; } && [ ! -f "$DIST_INDEX" ]; then
    if confirm_prereq "Node.js 18+"; then
      NODE_INSTALL_ATTEMPTED=1
      if ! install_node_prereq; then
        echo "[VoxPilot] Automatic Node.js installation was not available or failed." >&2
      fi
      hash -r 2>/dev/null || true
      NODE_MAJOR="$(detect_node_major)"
    fi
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
    if [ "$NODE_INSTALL_ATTEMPTED" -eq 1 ]; then
      echo "  Automatic installation did not provide Node.js 18+; install it manually and run this installer again." >&2
    fi
    echo "  Install Node.js LTS from https://nodejs.org/ or with your package manager (for example 'brew install node' or 'sudo apt install nodejs npm')." >&2
    echo "  Or pass --install-prereqs to try automatic installation." >&2
    exit 1
  fi
fi

# 6. Make launchers executable.
chmod +x "$ROOT/scripts/start.sh" "$ROOT/scripts/install.sh" "$ROOT/scripts/uninstall.sh" "$ROOT/Start VoxPilot.command" 2>/dev/null || true
if [ -f "$ROOT/Install VoxPilot.command" ]; then
  chmod +x "$ROOT/Install VoxPilot.command" 2>/dev/null || true
fi
if [ -f "$ROOT/Uninstall VoxPilot.command" ]; then
  chmod +x "$ROOT/Uninstall VoxPilot.command" 2>/dev/null || true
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
