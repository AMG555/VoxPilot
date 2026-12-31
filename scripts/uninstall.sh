#!/usr/bin/env bash
# VoxPilot uninstaller for Linux and macOS.
#
# From a checkout:
#   bash scripts/uninstall.sh
#
# From the internet (remote install at ~/.local/share/VoxPilot):
#   curl -fsSL https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/uninstall.sh | bash
#
# Options:
#   --purge-data        Also delete local data (SQLite DB, encrypted keys, voices, weights) and .env
#   --install-dir DIR   Target folder for remote installs (default: ${VOXPILOT_INSTALL_DIR:-~/.local/share/VoxPilot})
#   -h, --help          Show this help
#
# By default VoxPilot is stopped, shortcuts are removed, and generated runtime files
# (venv, node_modules, built UI) are deleted. In a source checkout the source tree
# and .env / backend/data are kept; in a remote install only .env, backend/data,
# and the .voxpilot-remote-install marker are kept so a second run with --purge-data
# can finish the job. A custom VOXPILOT_DATA_DIR outside the install folder is never deleted.

set -euo pipefail

PURGE=0
INSTALL_DIR_ARG=""

usage() {
  cat <<'EOF'
Usage: bash scripts/uninstall.sh [--purge-data] [--install-dir DIR]

  --purge-data        Also delete local data (SQLite DB, encrypted keys, voices, weights) and .env
  --install-dir DIR   Target folder for remote installs
  --help              Show this help

In a source checkout the source tree is kept and only generated runtime/build files
(backend/.venv, frontend/node_modules, frontend/dist) are removed.
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --purge-data)
      PURGE=1
      shift
      ;;
    --install-dir)
      if [ $# -lt 2 ] || [ -z "$2" ]; then
        echo "[VoxPilot] --install-dir needs a folder path." >&2
        exit 2
      fi
      INSTALL_DIR_ARG="$2"
      shift 2
      ;;
    --install-dir=*)
      INSTALL_DIR_ARG="${1#--install-dir=}"
      if [ -z "$INSTALL_DIR_ARG" ]; then
        echo "[VoxPilot] --install-dir needs a folder path." >&2
        exit 2
      fi
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[VoxPilot] Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

say() { printf '[VoxPilot] %s\n' "$*"; }
warn() { printf '[VoxPilot] %s\n' "$*" >&2; }
ok() { printf '[VoxPilot] %s\n' "$*"; }

SCRIPT_PATH="${BASH_SOURCE[0]:-}"
SCRIPT_DIR=""
if [ -n "$SCRIPT_PATH" ] && [ -f "$SCRIPT_PATH" ]; then
  SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd -P)"
fi

DEFAULT_REMOTE="${VOXPILOT_INSTALL_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/VoxPilot}"
ROOT=""
IS_REMOTE=0
if [ -n "$INSTALL_DIR_ARG" ]; then
  ROOT="$INSTALL_DIR_ARG"
  IS_REMOTE=1
elif [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/../backend/pyproject.toml" ]; then
  CANDIDATE="$(cd "$SCRIPT_DIR/.." && pwd -P)"
  ROOT="$CANDIDATE"
  DEFAULT_REMOTE_TRIM="${DEFAULT_REMOTE%/}"
  if [ -f "$ROOT/.voxpilot-remote-install" ] || [ "$ROOT" = "$DEFAULT_REMOTE_TRIM" ] || [ "$ROOT" = "${XDG_DATA_HOME:-$HOME/.local/share}/VoxPilot" ] || [ "$ROOT" = "$HOME/.local/share/VoxPilot" ]; then
    IS_REMOTE=1
  fi
else
  ROOT="$DEFAULT_REMOTE"
  IS_REMOTE=1
fi

# Normalize an existing root to its physical path (keeps comparisons safe).
ROOT_EXISTS=0
if [ -d "$ROOT" ]; then
  ROOT_EXISTS=1
  ROOT="$(cd "$ROOT" && pwd -P)"
fi
ROOT="${ROOT%/}"
if [ -z "$ROOT" ]; then
  ROOT="/"
fi

if [ "$IS_REMOTE" -eq 1 ]; then
  if [ "$ROOT_EXISTS" -eq 1 ] && [ ! -f "$ROOT/backend/pyproject.toml" ] && [ ! -f "$ROOT/.voxpilot-remote-install" ]; then
    echo "[VoxPilot] Refusing to remove '$ROOT': it does not look like a VoxPilot install (missing backend/pyproject.toml and .voxpilot-remote-install)." >&2
    exit 1
  fi
  say "Uninstalling VoxPilot from $ROOT ..."
else
  say "Uninstalling VoxPilot runtime files from source checkout $ROOT ..."
fi
if [ "$ROOT_EXISTS" -eq 0 ]; then
  warn "VoxPilot folder not found at $ROOT; cleaning shortcuts and stopping any matching process anyway."
fi

# Leave the install folder before deleting it.
if [ "$IS_REMOTE" -eq 1 ] && [ "$ROOT_EXISTS" -eq 1 ]; then
  CWD_PHYS="$(pwd -P 2>/dev/null || true)"
  case "$CWD_PHYS" in
    "$ROOT"|"$ROOT"/*)
      cd "${TMPDIR:-/tmp}" 2>/dev/null || cd /
      ;;
  esac
fi

# Stop a running instance started from this install folder.
if [ "$ROOT_EXISTS" -eq 1 ] && command -v pkill >/dev/null 2>&1; then
  say "Stopping any running VoxPilot process for $ROOT ..."
  pkill -f "$ROOT/backend/.venv/bin/python -m uvicorn app.main:app" 2>/dev/null || true
  pkill -f "$ROOT/scripts/start.sh" 2>/dev/null || true
  sleep 1
else
  say "No running VoxPilot process found for $ROOT."
fi

# Remove optional shortcuts/wrappers that point at this install.
BIN_DIR="${VOXPILOT_BIN_DIR:-$HOME/.local/bin}"
WRAPPER="$BIN_DIR/voxpilot"
WRAPPER_REMOVED=0
if [ -f "$WRAPPER" ] && grep -Fq "$ROOT/scripts/start.sh" "$WRAPPER" 2>/dev/null; then
  rm -f "$WRAPPER"
  WRAPPER_REMOVED=1
  ok "Removed launcher command: $WRAPPER"
fi

remove_launcher_if_owned() {
  local file="$1"
  if [ ! -f "$file" ]; then
    return 0
  fi
  if grep -Fq "$ROOT/scripts/start.sh" "$file" 2>/dev/null || { [ "$WRAPPER_REMOVED" -eq 1 ] && grep -Fq "$WRAPPER" "$file" 2>/dev/null; }; then
    rm -f "$file"
    ok "Removed launcher: $file"
  fi
}

if [ "$(uname -s)" = "Darwin" ]; then
  remove_launcher_if_owned "$HOME/Desktop/VoxPilot.command"
elif [ "$(uname -s)" = "Linux" ]; then
  APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  remove_launcher_if_owned "$APPS_DIR/voxpilot.desktop"
  DESKTOP_DIR=""
  if command -v xdg-user-dir >/dev/null 2>&1; then
    DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
  fi
  if [ -z "$DESKTOP_DIR" ]; then
    DESKTOP_DIR="$HOME/Desktop"
  fi
  remove_launcher_if_owned "$DESKTOP_DIR/VoxPilot.desktop"
fi

read_env_value() {
  local key="$1" file="$2"
  [ -f "$file" ] || return 1
  local line trimmed k v
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in
      ''|'#'*) continue ;;
      *=*) ;;
      *) continue ;;
    esac
    k="${line%%=*}"
    k="$(printf '%s' "$k" | tr -d '[:space:]')"
    if [ "$k" = "$key" ]; then
      v="${line#*=}"
      v="$(printf '%s' "$v" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
      v="${v%\"}"; v="${v#\"}"
      v="${v%\'}"; v="${v#\'}"
      printf '%s' "$v"
      return 0
    fi
  done < "$file"
  return 1
}

DATA_VALUE="${VOXPILOT_DATA_DIR:-}"
if [ -z "$DATA_VALUE" ] && [ -f "$ROOT/.env" ]; then
  DATA_VALUE="$(read_env_value VOXPILOT_DATA_DIR "$ROOT/.env" || true)"
fi
if [ -z "$DATA_VALUE" ]; then
  DATA_VALUE="./data"
fi
case "$DATA_VALUE" in
  /*) DATA_DIR="$DATA_VALUE" ;;
  *) DATA_DIR="$ROOT/backend/$DATA_VALUE" ;;
esac
if [ -d "$DATA_DIR" ]; then
  DATA_DIR="$(cd "$DATA_DIR" && pwd -P)"
fi
DATA_INSIDE_ROOT=0
case "$DATA_DIR" in
  "$ROOT"/*) DATA_INSIDE_ROOT=1 ;;
esac

if [ "$IS_REMOTE" -eq 0 ]; then
  for generated in \
    "$ROOT/backend/.venv" \
    "$ROOT/backend/voxpilot_backend.egg-info" \
    "$ROOT/frontend/node_modules" \
    "$ROOT/frontend/dist" \
    "$ROOT/frontend/.vite" \
    "$ROOT/frontend/tsconfig.tsbuildinfo"
  do
    if [ -e "$generated" ] || [ -L "$generated" ]; then
      rm -rf -- "$generated"
      ok "Removed generated file: $generated"
    fi
  done
  if [ "$PURGE" -eq 1 ]; then
    for config_file in "$ROOT/.env" "$ROOT/backend/.env"; do
      if [ -f "$config_file" ]; then
        rm -f -- "$config_file"
        ok "Removed config file: $config_file"
      fi
    done
    if [ "$DATA_INSIDE_ROOT" -eq 1 ] && [ -e "$DATA_DIR" ]; then
      rm -rf -- "$DATA_DIR"
      ok "Purged data directory: $DATA_DIR"
    elif [ "$DATA_INSIDE_ROOT" -eq 0 ] && [ -d "$DATA_DIR" ]; then
      warn "Custom VOXPILOT_DATA_DIR is outside the checkout and was left untouched: $DATA_DIR"
    fi
  else
    if [ "$DATA_INSIDE_ROOT" -eq 1 ] && [ -e "$DATA_DIR" ]; then
      warn "Kept your data at: $DATA_DIR"
    elif [ "$DATA_INSIDE_ROOT" -eq 0 ] && [ -d "$DATA_DIR" ]; then
      warn "Custom VOXPILOT_DATA_DIR was left untouched: $DATA_DIR"
    fi
    if [ -f "$ROOT/.env" ]; then
      warn "Kept your config at: $ROOT/.env"
    fi
    warn "To delete data and .env as well, run again with --purge-data."
  fi
  ok "Source checkout kept at $ROOT; runtime environment and build files were removed."
else
  if [ "$ROOT_EXISTS" -eq 0 ]; then
    warn "Nothing to remove at $ROOT."
  elif [ "$PURGE" -eq 1 ]; then
    if [ "$DATA_INSIDE_ROOT" -eq 0 ] && [ -d "$DATA_DIR" ]; then
      warn "Custom VOXPILOT_DATA_DIR is outside the install folder and was left untouched: $DATA_DIR"
    fi
    rm -rf -- "$ROOT"
    ok "Removed install directory: $ROOT"
  else
    KEEP=()
    [ -f "$ROOT/.env" ] && KEEP+=("$ROOT/.env")
    [ -f "$ROOT/backend/.env" ] && KEEP+=("$ROOT/backend/.env")
    [ -f "$ROOT/.voxpilot-remote-install" ] && KEEP+=("$ROOT/.voxpilot-remote-install")
    if [ "$DATA_INSIDE_ROOT" -eq 1 ] && [ -e "$DATA_DIR" ]; then
      KEEP+=("$DATA_DIR")
    fi

    is_kept_exact() {
      local p="$1" k
      for k in ${KEEP[@]+"${KEEP[@]}"}; do
        [ -n "$k" ] || continue
        if [ "$p" = "$k" ]; then
          return 0
        fi
      done
      return 1
    }

    is_kept_ancestor() {
      local p="$1" k
      for k in ${KEEP[@]+"${KEEP[@]}"}; do
        [ -n "$k" ] || continue
        case "$k" in
          "$p"/*) return 0 ;;
        esac
      done
      return 1
    }

    prune_dir() {
      local dir="$1" entry
      shopt -s nullglob
      for entry in "$dir"/* "$dir"/.[!.]* "$dir"/..?*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        if is_kept_exact "$entry"; then
          continue
        fi
        if [ -d "$entry" ] && [ ! -L "$entry" ] && is_kept_ancestor "$entry"; then
          prune_dir "$entry"
        else
          rm -rf -- "$entry"
        fi
      done
      shopt -u nullglob
    }

    prune_dir "$ROOT"
    ok "Removed VoxPilot program files from $ROOT"
    if [ -f "$ROOT/.env" ]; then
      warn "Kept your config at: $ROOT/.env"
    fi
    if [ "$DATA_INSIDE_ROOT" -eq 1 ] && [ -e "$DATA_DIR" ]; then
      warn "Kept your data at: $DATA_DIR"
    elif [ "$DATA_INSIDE_ROOT" -eq 0 ] && [ -d "$DATA_DIR" ]; then
      warn "Custom VOXPILOT_DATA_DIR was left untouched: $DATA_DIR"
    fi
    warn "To delete the kept data and .env, run the uninstaller again with --purge-data, or delete the remaining folder."
  fi
fi

if [ "$DATA_DIR" != "$ROOT/backend/data" ]; then
  warn "Configured data directory: $DATA_DIR"
fi
ok "VoxPilot uninstall finished."
