# Changelog

Notable changes to VoxPilot are recorded here. Versions identify source snapshots of an **experimental** project; they do not promise production stability, real-time behavior, or low latency.

## [Unreleased]

### Added

- **OmniVoice speed/quality control (opt-in):** `omnivoice_num_step` in `PATCH /api/settings` and `.env` (`OMNIVOICE_NUM_STEP`, default `0` = each bundle's own steps; `4–64` overrides all OmniVoice voices), plus **Settings → Speech & Language → OmniVoice Clone Speed** with an explicit warning that lower steps can reduce warm synthesis time roughly proportionally at possible similarity/prosody quality cost and are not listener-validated. Imported bundle metadata is never mutated.
- **Safe uninstallers:** `Uninstall VoxPilot.bat`, `Uninstall VoxPilot.command`, `scripts/uninstall.ps1`, and `scripts/uninstall.sh`. They stop matching VoxPilot processes, remove only shortcuts/launchers owned by the current install, and delete generated runtime/build files. By default they keep `.env` and data; `-PurgeData` / `--purge-data` also removes local data and `.env`. A custom `VOXPILOT_DATA_DIR` outside the install folder is never deleted automatically, remote installs keep a hidden `.voxpilot-remote-install` marker so a second purge run can finish the job, and unrelated folders are refused.
- **Optional prerequisite bootstrap for installers:** when Python 3.11+ or Node.js 18+ is missing, interactive installs ask before using `winget` (Windows) or Homebrew/`apt-get`/`dnf`/`pacman`/`zypper` (macOS/Linux). Pass `-InstallPrereqs` / `--install-prereqs` to opt in without a prompt, or `-NoPrompt` / `--no-prompt` to stop with manual instructions. The installer probes standard Python/Node install locations and refreshes `PATH` after installing, so newly installed tools are picked up without reopening the terminal. System packages are never changed silently.

### Changed

- **Clearer GPU latency expectations:** the hardware estimator now distinguishes CUDA VRAM classes with wide unmeasured bands (8–12 GB `0.6`, 12–16 GB `0.4–0.6`, 16 GB+ `0.3–0.5`, still `hardware_scaled`), labels scaled clone cards as estimates, and documents that high-end CUDA GPUs are expected to be substantially faster without claiming measured or real-time performance. README and latency docs now include a practical "what to expect on your hardware" table and honest usage paths (CPU streaming/Edge presets vs. 4 GB local clone vs. unmeasured faster-GPU estimates).
- Windows remote installer copies root dotfiles (`Get-ChildItem -Force`), ensuring `.env.example` and other dotfiles are present from the downloaded zip.
- Unix installer makes the new uninstaller launchers executable and finds Homebrew's keg-only Python 3.13/3.12 paths on macOS.
- Installation docs and README now document prerequisite prompts, unattended flags, default-keep vs purge uninstall behavior, remote purge commands, and the exact verification limits.

## [0.2.0] - 2026-12-31

First tagged source release. There are no prebuilt binaries or bundled model weights: the one-click flows download source and build locally, and speech weights remain explicit opt-in downloads inside the app.

VoxPilot is a self-hosted experimental voice companion for talking with cloned voices — your own, or voices of people you love. The LLM supplies conversation quality; a `.voxpersona` clone imported from VoxForge carries identity. Local cloned speech can take seconds to tens of seconds per sentence and a minute or more to load cold. It is not a real-time or low-latency product.

### Added

- **Speech pipeline and local cloning** ([#1](https://github.com/AMG555/VoxPilot/pull/1)): `POST /api/tts` with shared voice-selection routing, serialized local synthesis, explicit empty/fallback notices, and a 180 s local-clone websocket timeout; OmniVoice CUDA dtype selection, CPU audio-tokenizer offload on small GPUs, cached clone prompts, sentence-aligned conditioning slices, fast decoder, deterministic seed retries, and dialect/accent mapping; Pocket TTS Multilingual streaming CPU engine; websocket prewarming and sentence-awaiting eager speech chunks with turn supersession; VAD silence tail default reduced from 420 ms to 320 ms; Silero VAD ONNX pinned to v5.1.2 by SHA-256; restricted-license acknowledgment stored in app settings; VoxForge `.voxpersona` validation, normalization, extra references, and export; V3 vision and RAM-only live-frame guards.
- **Natural spoken-style guidance** ([#2](https://github.com/AMG555/VoxPilot/pull/2)): spoken-style hints for 69 language/dialect tags (including Malayalam, Hindi, Tamil, Arabic dialects, Cantonese, and polite European register defaults); non-default-language and voice-mode reminders appended in-flight to the latest user message only so stored transcripts stay clean; explicit language directives and STT language detection passed through local and remote STT; audio turns marked `voice_mode` while text turns stay unchanged.
- **Hardware-based experimental latency estimates** ([#3](https://github.com/AMG555/VoxPilot/pull/3)): `GET /api/system/hardware` now returns calibrated latency ranges, basis labels (`measured_reference`, `hardware_scaled`, `network_dependent`), source notes, and a disclaimer; Settings → Engines shows a "Latency estimate (experimental)" panel with a "not real-time" badge.
- **Speech Studio and license acknowledgment UI** ([#4](https://github.com/AMG555/VoxPilot/pull/4)): synthesize up to 4000 characters with the selected voice in the Voice Library, inspect route/fallback/network disclosure, preview playback, and download WAV; RTK Query mutations for `/api/tts` and engine license acknowledgment; restricted-license acknowledgment dialog and status handling in Settings → Engines.
- **Performance and voice-call recovery** ([#5](https://github.com/AMG555/VoxPilot/pull/5)): lazy-loaded Markdown and function-form vendor splitting so initial JS stays small (428.20 KB raw / 131.99 KB gzip; Markdown deferred); one-time reload on service-worker controller change to avoid stale dynamic-import white screens; friendlier microphone errors, scoped/deduped notices, and mic-permission retry on unmute; newer-turn playback supersedes older turns; call end clears live frame and voice notices; welcome screen and metadata label the app experimental with possible delays.
- **One-click installers and launchers** ([#6](https://github.com/AMG555/VoxPilot/pull/6)): `Install VoxPilot.bat`, `Start VoxPilot.bat`, `Install VoxPilot.command`, `Start VoxPilot.command`, and `scripts/install.ps1`, `scripts/start.ps1`, `scripts/install.sh`, `scripts/start.sh`. Supports checkout and remote bootstrap installs, editable `[speech,edge]` install with base-only fallback, `npm ci` + PWA build, root `.env` creation, optional shortcuts, health-gated browser launch, healthy-instance reuse, and foreign-port conflict errors. `.env.example` now defaults `VOXPILOT_HOST=127.0.0.1` with LAN/Tailscale guidance.
- **Documentation and screenshots** ([#7](https://github.com/AMG555/VoxPilot/pull/7)): rewritten README with honest experimental positioning, fresh inspected screenshots and social preview, updated architecture diagram, and dedicated guides for installation, VoxForge cloning/import, hardware and latency, and optimization/lightweightness.

### Changed

- Frontend package version aligned to `0.2.0` alongside the backend.
- Documentation consistently states actual delays, cold-start behavior, and verification gaps instead of low-latency or high-performance claims.

### Fixed

- Strict mypy compatibility for CUDA stream/graph helpers and NumPy PCM conversion; offline OmniVoice language-map tests fall back to a bundled 646-code snapshot when the optional package cannot import ([#1](https://github.com/AMG555/VoxPilot/pull/1)).
- Empty or fallback speech is surfaced explicitly instead of silently disappearing.
- Microphone errors, stale service-worker chunks, overlapping playback, and leftover call state no longer leave the voice UI stuck.

### Verification at release

- Backend (`backend/`): `pytest -q` 247 passed; `ruff check app tests` clean; `mypy app` clean (51 source files).
- Frontend (`frontend/`): `npm run typecheck` clean; `npm run lint` clean; `npm test` 45 passed (11 files); `npm run build` succeeds.
- Browser walkthrough: 5-step Playwright flow covering welcome, Voice Library / `.voxpersona` import / Speech Studio, chat, Settings → Engines latency estimates, and Settings → Speech & Language, with 0 console errors/warnings/page errors/failed requests.

### Known limitations

- Latency is dominated by local Python/CUDA TTS inference on modest GPUs; OmniVoice is non-streaming per sentence chunk and can take seconds to tens of seconds.
- Installers require Python 3.11+, Node.js 18+, and network access to PyPI/npm/GitHub; they build locally and do not verify a source-archive signature.
- macOS/Linux installers were syntax-checked but not executed on real macOS/Linux hosts in this release's verification.
- The verification host has no physical microphone or audio output; voice browser flows used a fake test-only microphone and controllable mock STT. No human-listener similarity/accent evaluation is included.
- `POST /api/tts` and Voice Library Speech Studio synthesize cloned voices; VoxForge remains a separate project and must not be required at runtime. There is no in-app microphone cloning.

[0.2.0]: https://github.com/AMG555/VoxPilot/releases/tag/v0.2.0
