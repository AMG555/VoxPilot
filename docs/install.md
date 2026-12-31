# Install VoxPilot

VoxPilot is an **experimental** self-hosted voice companion. It is not a real-time, low-latency product: local cloned speech can take **seconds to tens of seconds per sentence**, and models can take **a minute or more to load cold**. Read [Hardware and latency](hardware-and-latency.md) before expecting conversational speed.

The installers automate the boring parts — Python virtual environment, backend packages, production web UI build, `.env` copy, shortcuts, and first launch — but they **never download speech model weights** and never ask for API keys. Model weights are installed later, on demand, from **Settings → Engines** in the UI.

---

## What the one-click installer does

| Step | Windows | macOS / Linux |
| --- | --- | --- |
| Missing Python / Node.js | If missing, asks before trying `winget` (or pass `-InstallPrereqs`) | If missing and the terminal is interactive, asks before trying Homebrew (macOS) or `apt-get`/`dnf`/`pacman`/`zypper` (Linux); pass `--install-prereqs` for unattended opt-in |
| Python environment | Creates `backend\.venv` (Python 3.11+ required, 3.13 recommended) | Creates `backend/.venv` (Python 3.11+ required, 3.13 recommended) |
| Backend packages | `pip install -e "backend[speech,edge]"`; if optional speech packages fail, warns and falls back to core packages only | Same, using `backend[speech,edge]` |
| Web UI | `npm ci` + `npm run build` (Node.js 18+ required) into `frontend/dist`; reuses an existing build if Node is missing | Same |
| Config | Copies `.env.example` → `.env` **only if `.env` does not exist** | Same |
| Shortcuts | Desktop and Start Menu `VoxPilot.lnk` pointing at `Start VoxPilot.bat` | Linux: `~/.local/bin/voxpilot`, application-menu entry, Desktop `VoxPilot.desktop`. macOS: `~/Desktop/VoxPilot.command` |
| First launch | Starts `scripts/start.ps1`, waits for `/api/system/health`, opens the browser | Starts `scripts/start.sh`, waits for `/api/system/health`, opens the browser |
| Model weights | **Not downloaded** | **Not downloaded** |
| Cloning extra | **Not installed** by default (see [Enable cloning engines](#enable-cloning-engines)) | **Not installed** by default |

At the end VoxPilot runs on `http://127.0.0.1:8000` by default. The backend serves the built `frontend/dist` UI, so no separate web server is needed after install.

> **Not a prebuilt binary.** There are no published release installers/binaries yet. The "one-click" flow downloads the repository source and builds it locally, so the machine needs Python 3.11+, Node.js 18+ (LTS), and an internet connection for Python/npm packages. Missing prerequisites can be installed through `winget` (Windows) or Homebrew/your Linux package manager only when you opt in (`-InstallPrereqs` / `--install-prereqs`) or answer **Y** to the interactive prompt; automatic installation needs network access and may need elevation/`sudo`. The installer never changes system packages silently.
>
> **Platform status:** Windows and the Unix shell scripts were smoke-tested in this project's verification environment, but macOS/Linux were not run on physical hosts. See [Verification status and limitations](#verification-status-and-limitations).

---

## Install from a checkout (easiest)

### Windows

1. Download or clone this repository.
2. Double-click **`Install VoxPilot.bat`** in the repository folder.
3. When it finishes, VoxPilot starts and opens `http://127.0.0.1:8000` in your browser.
4. Later, double-click **`Start VoxPilot.bat`** (or the **VoxPilot** Desktop/Start Menu shortcut) to launch it again.
5. To uninstall, double-click **`Uninstall VoxPilot.bat`** (keeps `.env` and `backend\data` by default).

If Python 3.11+ or Node.js 18+ is missing, an interactive install asks whether to try installing it with `winget` (answer **Y**), or run with `-InstallPrereqs` to opt in without a prompt. It probes standard Python/Node install paths after installing, so you usually do not need to reopen the window; if automatic installation is unavailable, it stops with manual install commands.

If Windows shows a SmartScreen prompt, choose **More info → Run anyway** (the batch file runs the included PowerShell script with `-ExecutionPolicy Bypass`). If a window closes immediately on error, open PowerShell in the repository folder and run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

### macOS

1. Download or clone this repository.
2. Double-click **`Install VoxPilot.command`**.
   - If macOS blocks it because the file was downloaded from the internet, right-click it and choose **Open**, or run `chmod +x "Install VoxPilot.command" && xattr -dr com.apple.quarantine "Install VoxPilot.command"` once in Terminal.
3. It installs, starts VoxPilot, and opens `http://127.0.0.1:8000`.
4. Later, double-click **`Start VoxPilot.command`** or the `VoxPilot.command` launcher on your Desktop.
5. To uninstall, double-click **`Uninstall VoxPilot.command`** (keeps `.env` and `backend/data` by default).

If Python 3.11+ or Node.js 18+ is missing, the installer asks before trying Homebrew (`brew install python@3.13` or `brew install node`), or run `bash scripts/install.sh --install-prereqs` to opt in. Homebrew must already be installed for the automatic macOS path; otherwise the installer prints manual download links.

From Terminal instead:

```bash
bash scripts/install.sh
```

### Linux

`.command` files are a macOS convenience; on Linux run the shell installer from a terminal:

```bash
bash scripts/install.sh
```

If Python 3.11+ or Node.js 18+ is missing in an interactive terminal, the installer asks before using `apt-get`, `dnf`, `pacman`, or `zypper` (you may be asked for your `sudo` password). Pass `--install-prereqs` to opt in up front, or install the packages manually and run the installer again.

The installer makes the launchers executable, creates `~/.local/bin/voxpilot`, adds `~/.local/share/applications/voxpilot.desktop` (application menu) and a Desktop `VoxPilot.desktop` launcher when possible. Launch later with `voxpilot` (if `~/.local/bin` is on your `PATH`), the application menu, the Desktop file (some desktops require right-click → **Allow Launching**), or `bash scripts/start.sh`. Uninstall with `bash scripts/uninstall.sh`.

Debian/Ubuntu may need `sudo apt install python3-venv` if `python3 -m venv` fails.

---

## Remote one-line install (downloads source from GitHub)

These commands download `main` from GitHub instead of requiring a prior clone. They still build locally and still need Python 3.11+ and Node.js 18+.

**Windows (PowerShell):**

```powershell
irm https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/install.ps1 | iex
```

Installs into `%LOCALAPPDATA%\Programs\VoxPilot` by default. If that folder is an existing git checkout, the script runs `git pull --ff-only`; otherwise it downloads the `main` zip archive.

**macOS / Linux:**

```bash
curl -fsSL https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/install.sh | bash
```

Installs into `${XDG_DATA_HOME:-$HOME/.local/share}/VoxPilot` by default (usually `~/.local/share/VoxPilot`). Prefers `curl` + `tar`; falls back to `git clone` (or `git pull --ff-only` when the target is already a git checkout).

Pass options through the pipe with `bash -s --`:

```bash
# Opt into package-manager prerequisite installation while piped
curl -fsSL https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/install.sh | bash -s -- --install-prereqs

# Other options, for example no launch
curl -fsSL https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/install.sh | bash -s -- --no-launch
```

Because piped input is not an interactive terminal, the Unix one-liner never prompts for prerequisite installation; pass `--install-prereqs` explicitly if you want it to try. The Windows `irm ... | iex` one-liner runs in your PowerShell console and can prompt with `Read-Host`; to opt in without a prompt, save and run the script:

```powershell
irm https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/install.ps1 -OutFile "$env:TEMP\install-voxpilot.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:TEMP\install-voxpilot.ps1" -InstallPrereqs
```

---

## Installer options

| Windows (`install.ps1`) | macOS / Linux (`install.sh`) | Effect |
| --- | --- | --- |
| `-Minimal` | `--minimal` | Install only core backend packages (no `faster-whisper`, `onnxruntime`, `kokoro-onnx`, `piper-tts`, `edge-tts`). Smallest download, no local speech yet. |
| `-SkipFrontend` | `--skip-frontend` | Reuse an existing `frontend/dist` build. Fails if `frontend/dist/index.html` is missing. Useful without Node.js after one build. |
| `-NoShortcuts` | `--no-shortcuts` | Do not create Desktop/Start Menu/application-menu/CLI launchers. |
| `-NoLaunch` | `--no-launch` | Install only; do not start VoxPilot at the end. |
| `-InstallDir DIR` | env `VOXPILOT_INSTALL_DIR` | Target folder for remote download mode. Ignored in local-checkout mode (the checkout folder is used). |
| `-InstallPrereqs` | `--install-prereqs` | Try to install missing Python 3.11+ or Node.js 18+ with `winget` (Windows) or Homebrew/`apt-get`/`dnf`/`pacman`/`zypper` (macOS/Linux). Never changes system packages unless this flag is passed or the interactive prompt is answered **Y**. |
| `-NoPrompt` | `--no-prompt` | Never ask before installing prerequisites; stop with manual install instructions instead unless `-InstallPrereqs` / `--install-prereqs` was also passed. Piped Unix input, CI, and non-console hosts already behave as non-interactive. |
| env `VOXPILOT_NO_BROWSER=1` or `start.ps1 -NoBrowser` | `--no-browser` or env `VOXPILOT_NO_BROWSER=1` | Start VoxPilot without auto-opening the browser. |

Unix also honors `VOXPILOT_BIN_DIR` for the `voxpilot` CLI wrapper location (default `~/.local/bin`). Set `VOXPILOT_INSTALL_DIR` to choose a custom target for the remote Unix one-liner.

Examples:

```powershell
# Windows: install without optional speech packages and without launching
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Minimal -NoLaunch -NoShortcuts

# Windows: allow winget to install missing Python/Node, unattended
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1 -InstallPrereqs -NoPrompt

# Windows remote install into a custom folder (save then invoke with -InstallDir "D:\Apps\VoxPilot")
irm https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/install.ps1 -OutFile "$env:TEMP\install-voxpilot.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:TEMP\install-voxpilot.ps1" -InstallDir "D:\Apps\VoxPilot"
```

```bash
# macOS / Linux
bash scripts/install.sh --minimal --no-launch
bash scripts/install.sh --install-prereqs --no-prompt
VOXPILOT_INSTALL_DIR="$HOME/Apps/VoxPilot" bash scripts/install.sh --no-shortcuts
```

---

## Start, stop, update, uninstall

### Start and stop

`Start VoxPilot.bat` (Windows) and `Start VoxPilot.command` / `bash scripts/start.sh` (macOS/Linux) do the same thing:

- Load key/value pairs from the root `.env` into the process environment without overriding variables that are already set.
- Read `VOXPILOT_HOST` (default `127.0.0.1`) and `VOXPILOT_PORT` (default `8000`).
- If `http://<host>:<port>/api/system/health` already returns OK, **do not start a second copy**: print the URL, optionally open the browser, and exit successfully.
- If the port is held by a different program, exit with a clear error telling you to set `VOXPILOT_PORT`.
- Otherwise start `uvicorn app.main:app` from the `backend/` folder (so the default `VOXPILOT_DATA_DIR=./data` lands in `backend/data`), wait for the health check, open the browser, and keep running in the foreground. Press **Ctrl+C** to stop. The Windows script also stops its backend process when it exits.

`run.ps1` / `run.sh` are the **development** launchers: they create the `.venv` with `backend[dev]` if missing, run Vite on `http://localhost:5173`, proxy `/api` and `/ws` to the backend on `127.0.0.1:8000`, and are not the production path.

### Update

- **From a checkout:** `git pull`, then run the installer again (or `bash scripts/install.sh`). Your `.env` and `data/` are preserved; the installer reuses `backend/.venv` and rebuilds `frontend/dist` if Node is available.
- **Remote one-liner:** run it again. On Windows, an existing git checkout in the target folder runs `git pull --ff-only`; otherwise the `main` zip is downloaded over the target folder. On macOS/Linux with `curl`+`tar`, the `main` tarball is copied over the target (existing `.env` is not overwritten). Custom files inside the install folder are not cleaned up.

### Uninstall

`Uninstall VoxPilot.bat` (Windows), `Uninstall VoxPilot.command` (macOS), `scripts/uninstall.ps1`, and `scripts/uninstall.sh` stop a matching running instance, remove launchers/shortcuts that point at **this** install, and remove generated runtime/build files.

**What is kept by default**

- **Source checkout:** the git/source tree stays. Only generated files are deleted: `backend/.venv`, `backend/voxpilot_backend.egg-info`, `frontend/node_modules`, `frontend/dist`, `frontend/.vite`, and `frontend/tsconfig.tsbuildinfo`. Your `.env` and `backend/data/` are kept, so you can reinstall later without losing conversations, API keys, imported voices, or model weights.
- **Remote install** (`%LOCALAPPDATA%\Programs\VoxPilot` or `~/.local/share/VoxPilot`): program files are deleted. Only `.env`, `backend/data/` (or a configured data folder inside the install directory), and the hidden `.voxpilot-remote-install` marker are kept. The marker lets the uninstaller recognize the leftover folder later so a purge run can finish removing it.

**Full removal with data (`-PurgeData` / `--purge-data`)**

- Removes `.env` (and `backend/.env` if present) and the data directory inside the install folder, including `voxpilot.db`, encrypted key material, `voices/`, and downloaded `models/`.
- In a source checkout, source files stay; in a remote install, the whole install directory is removed.
- **Safety:** if `VOXPILOT_DATA_DIR` resolves to a path outside the install folder, it is **never** deleted automatically. The uninstaller prints the path so you can remove it yourself. Running the uninstaller against a folder that is not a VoxPilot install fails instead of deleting it.
- Saved API keys and provider secrets live in the SQLite database / key file inside the data directory. Back up what you need before purging.

**Windows**

```powershell
# From a checkout: double-click Uninstall VoxPilot.bat, or:
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall.ps1

# From a checkout, also delete local data and .env:
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall.ps1 -PurgeData

# Remote install (default folder): keeps .env and backend\data
irm https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/uninstall.ps1 | iex

# Remote install: purge (save first so parameters can be passed)
irm https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/uninstall.ps1 -OutFile "$env:TEMP\uninstall-voxpilot.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:TEMP\uninstall-voxpilot.ps1" -PurgeData
```

Pass `-InstallDir "D:\Apps\VoxPilot"` (or set `VOXPILOT_INSTALL_DIR`) when the remote install was placed in a custom folder. The saved-script form can also add `-InstallDir` to a purge run.

**macOS / Linux**

```bash
# From a checkout (keeps source, .env, and backend/data by default):
bash scripts/uninstall.sh

# From a checkout, also delete local data and .env:
bash scripts/uninstall.sh --purge-data

# Remote install (default folder): keeps .env and backend/data
curl -fsSL https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/uninstall.sh | bash

# Remote install: purge everything inside the install folder
curl -fsSL https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/uninstall.sh | bash -s -- --purge-data
```

For a custom remote target, set `VOXPILOT_INSTALL_DIR="$HOME/Apps/VoxPilot"` or pass `--install-dir "$HOME/Apps/VoxPilot"`. If a previous default uninstall kept `.env` and `backend/data`, rerunning the piped uninstaller with `--purge-data` (or `-PurgeData` on Windows) recognizes the leftover folder and removes it.

**Docker**

If you used Docker: `docker compose down`, then delete the `./data` folder and Caddy volumes if desired.

---

## Enable cloning engines

The default one-click install covers chat, local speech runtime packages (`[speech]`), and the opt-in Edge TTS client (`[edge]`). **Cloned-voice synthesis needs additional pieces** and is intentionally opt-in because cloning packages and weights are large:

1. **Python cloning packages.** With the virtual environment created by the installer:

   ```powershell
   # Windows (from the repo root)
   .\backend\.venv\Scripts\python.exe -m pip install -e "backend[cloning]"
   ```

   ```bash
   # macOS / Linux (from the repo root)
   ./backend/.venv/bin/python -m pip install -e "backend[cloning]"
   ```

   This installs the optional cloning runtime packages (`pocket-tts`, `chatterbox-tts`, `qwen-tts`, `soundfile`). It does **not** download model weights.

   **OmniVoice** requires the upstream `omnivoice` Python package and a CUDA-enabled PyTorch build installed into `backend/.venv` separately (see the OmniVoice upstream instructions). It is not included in the `[cloning]` extra. In testing, CPU OmniVoice synthesis was unusable; practical OmniVoice use needs a CUDA GPU with 4 GB+ VRAM.

   GPU acceleration for PyTorch-based engines needs CUDA-enabled PyTorch wheels matching your GPU/driver. Installing CUDA PyTorch is a multi-GB download — do it deliberately and only if you need GPU cloning.

2. **Model weights.** Start VoxPilot, open **Settings → Engines**, review engine status, language coverage, license, and size, acknowledge any restricted license (OmniVoice is CC-BY-NC), then click **Install** for the engine you want. Weights are SHA-256 verified and cancellable. Startup, chat, and voice import never download anything.

3. **Import a `.voxpersona` voice** in **Voice Library** and confirm it shows **Clone ready** (not **Fallback only**). See [Voice cloning with VoxForge](voice-cloning-voxforge.md).

Gated engines (IndicF5, legacy Pocket TTS cloning) show manual upstream instructions instead of an install button: accept the model terms on Hugging Face, authenticate (`huggingface-cli login`), and place weights where the engine card says. `pocket-tts-multilingual` (~418 MiB, CC-BY-4.0, 7 languages including Malayalam) is non-gated and installs from the UI.

---

## First run in the UI

1. **Settings → Models** — the `LLM_*` values in `.env` seed an `env-default` provider on first start (default: Ollama at `http://localhost:11434/v1`, model `qwen3:8b`). Add or edit a provider, test the connection, discover or add a model manually, and choose the global default. API keys are write-only and stored encrypted server-side.
2. **Settings → Engines** — check detected hardware, recommended engines, and the **Latency estimate (experimental)** panel; install optional weights only if you need them.
3. **Voice Library** (bottom-left voice chip) — import a `.voxpersona` file from VoxForge, or pick a built-in preset.
4. **Settings → Speech & Language** — choose fallback policy, preferred TTS engine, optional OmniVoice speed/quality step override, optional Edge TTS consent, optional remote STT rescue, and optional remote TTS. Remote options stay off until enabled; OmniVoice step `0` preserves each imported bundle's default.
5. **Language pill** in the top bar — leave `Auto` or pick a BCP-47 tag such as `ml-IN`.
6. Send a text message with **Read aloud** enabled, or open **Voice Call**. Expect delays with local cloned voices.

Voice Call uses the browser microphone. On phones or any non-`localhost` origin, browsers require **HTTPS** for `getUserMedia` (see Docker Compose below or put a TLS reverse proxy in front of VoxPilot).

---

## Manual setup (without the installers)

### Native development run

Requirements: Python 3.11+, Node.js 18+ (Node 22 recommended, matching CI).

```powershell
# Windows — from the repository root
.\run.ps1
```

```bash
# macOS / Linux — from the repository root
chmod +x run.sh && ./run.sh
```

Open `http://localhost:5173`. `run.ps1`/`run.sh` create `backend/.venv` with `backend[dev]` if missing and install frontend dependencies with `npm install`.

To install optional extras manually into `backend/.venv`:

```bash
pip install -e "backend[speech]"    # Faster-Whisper/CT2, ONNX Runtime, Kokoro-ONNX, Piper
pip install -e "backend[cloning]"   # Pocket TTS, Chatterbox, Qwen3-TTS, soundfile
pip install -e "backend[edge]"      # Edge TTS client + soundfile
```

`run.ps1`/`run.sh` copy `.env.example` to `.env` when missing. For direct production-style runs without the start scripts, either run the Python process from `backend/` with a `backend/.env` file, or export the variables yourself:

```bash
cd backend
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The backend serves `frontend/dist` at `/` when that folder exists (`npm run build` in `frontend/` first). A stale `frontend/dist` shadows UI changes when you run only the backend.

### Docker Compose (server + SearXNG + Caddy HTTPS for phones)

```bash
cp .env.example .env
# Edit .env: set LLM credentials, and set VOXPILOT_ACCESS_TOKEN before exposing it
docker compose up -d --build
```

- `voxpilot` builds the UI in a Node stage (Node 22) and runs the backend from `python:3.11-slim`; the image installs `backend[speech]` only — cloning engines, Edge TTS, and remote speech packages are **not** in the default image.
- Data persists in `./data` mounted at `/data` (`VOXPILOT_DATA_DIR=/data`).
- Ports: `8000` (VoxPilot HTTP), `80`/`443` (Caddy). The bundled `deploy/Caddyfile` uses `tls internal` and reverse-proxies to `voxpilot:8000`; replace `:443` with your domain or Tailscale MagicDNS name for automatic certificates, and note that WebSocket auth passes `?token=` in the URL when configuring access logs.
- For phones on Tailscale without Docker/Caddy: `tailscale serve https / http://127.0.0.1:8000`.
- `.env` is read by Compose via `env_file: .env`. `.env.example` defaults to `VOXPILOT_HOST=127.0.0.1` for local native runs; inside the container the Dockerfile sets `VOXPILOT_HOST=0.0.0.0` and the port mapping exposes it. Set `VOXPILOT_ACCESS_TOKEN` whenever you expose the server beyond loopback.

---

## Verification status and limitations

- **Windows installer and uninstaller:** on Windows PowerShell 5.1, the current installer was run on a fresh temporary copy with `-Minimal -SkipFrontend -NoShortcuts -NoLaunch -NoPrompt`: it created `.env` and `backend\.venv`, installed core backend packages, reused the existing `frontend\dist`, and did not create shortcuts, a remote marker, or touch the working development `.venv`. The uninstaller then removed the generated files while keeping `.env` and source files. Separately, temporary fixture tests covered checkout default/purge, remote default then second-run purge, custom internal data, external `VOXPILOT_DATA_DIR` preservation, refusal of unrelated folders, and the batch launcher's self-cleanup. An earlier 0.2.0 pass also verified the built web UI and `scripts/start.ps1` serving `/api/system/health`, the UI, the web manifest, and `/api/system/hardware` before being stopped.
- **Unix shell scripts:** all `.sh`/`.command` files passed `bash -n`. Under WSL, `scripts/uninstall.sh` was executed against temporary fixtures for checkout default/purge, external data retention, remote default then second-run purge, owned launcher cleanup, and unrelated-folder refusal. `scripts/install.sh` was also exercised for missing-Python non-interactive behavior, `--install-prereqs` with no package manager, and a fake `apt-get` prerequisite flow that installed a stub Python. These were **not** run on physical macOS or Linux hosts, and real Homebrew/`apt-get`/`dnf`/`pacman`/`zypper` installs were not performed in this environment.
- **Prerequisite automation limits:** `winget` was not available on the verification host, so real Windows Python/Node bootstrapping was not executed end to end. Automatic prerequisite installation needs network access and may require elevation; if the package manager is missing or fails, the installers stop with manual instructions. No system packages are changed unless you pass `-InstallPrereqs`/`--install-prereqs` or answer **Y** at the interactive prompt.
- Installers require network access to PyPI, npm, and (in remote mode) GitHub. They do not verify a release signature or checksum of the downloaded source archive.
- Cloned-voice quality and speed depend entirely on the engine, weights, GPU, and reference clip. See [Hardware and latency](hardware-and-latency.md).

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Installer says Python 3.11+ not found | Answer **Y** to the interactive `winget`/Homebrew/package-manager prompt, pass `-InstallPrereqs` / `--install-prereqs`, or install Python 3.11+ manually from `python.org` / your package manager (on Windows tick **Add python.exe to PATH**). On Debian/Ubuntu, installing Python may also need `sudo apt install python3-venv`. |
| Installer says Node.js 18+ required | Answer **Y** to the automatic install prompt, pass `-InstallPrereqs` / `--install-prereqs`, install Node.js LTS from `nodejs.org`, or build once elsewhere and copy `frontend/dist`, then use `-SkipFrontend` / `--skip-frontend`. |
| Installer says `winget` is not available (or Homebrew/package manager missing) | Install Python/Node.js manually from the links in the error, or install the package manager first (`winget` via Microsoft Store/App Installer, Homebrew from `brew.sh`). Then run the installer again. |
| Optional speech packages failed to install | Installer continues with core packages. Retry later with the printed `pip install -e "...[speech,edge]"` command. |
| Start script says port 8000 is in use | Another program holds the port. Set `VOXPILOT_PORT=8001` (or another free port) in `.env` and start again. |
| Start script says VoxPilot is already running | It only opens the browser and exits. To restart, stop the existing VoxPilot process first. |
| Browser shows an old UI after an update | Hard-reload (Ctrl+Shift+R). The PWA service worker uses auto-update and reloads once on a controller change, but a stale tab may need a refresh. |
| Voice Call says microphone permission denied / not found | Allow microphone access for the site. On phones use HTTPS (Docker Compose Caddy or Tailscale Serve). A missing/blocked physical mic cannot be worked around. |
| Cloned voice shows **Fallback only** | No compatible clone engine is installed for that voice's language, or weights/extra packages are missing. Open **Settings → Engines** to see the status (`missing_package`, `weights_missing`, `restricted_ack_required`, `not_supported`) and install the needed package/weights. |
| Edge TTS option is greyed out or returns `TTS_UNAVAILABLE` | Edge TTS is off by default; enable it in **Settings → Speech & Language** (preset voices only, text leaves the host). Some locales have no Edge voice (for example `pa-IN`), and upstream Edge can stall or fail — failures appear as notices. |
| Backend log says `Missing package` for an engine | Install its Python extra (see [Enable cloning engines](#enable-cloning-engines)); the engine card in Settings → Engines names the package and extra. |
| Uninstall finished but `.env` and `backend/data` are still there | Expected default: data is kept unless you pass `-PurgeData` / `--purge-data`. Rerun the uninstaller with the purge flag, or delete the leftover folder. A custom `VOXPILOT_DATA_DIR` outside the install folder is intentionally never deleted automatically; the uninstaller prints its path. |
| Uninstaller refuses to remove a folder | Remote-mode uninstall only deletes folders that contain `backend/pyproject.toml` or the `.voxpilot-remote-install` marker. Remove unrelated folders manually if you are sure. |
