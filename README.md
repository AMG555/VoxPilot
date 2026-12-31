<div align="center">

# VoxPilot

**An experimental, self-hosted voice companion for talking with cloned voices — your own, or voices of people you love.**

*Your server. Your model. Your voice.*

[![License: AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg)](LICENSE)
[![Status: Experimental](https://img.shields.io/badge/status-experimental-f59e0b.svg)](#experimental-read-this-first)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB.svg)](backend/pyproject.toml)
[![React 19 + PWA](https://img.shields.io/badge/frontend-React%2019%20PWA-38bdf8.svg)](frontend/package.json)
[![CI](https://github.com/AMG555/VoxPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/AMG555/VoxPilot/actions/workflows/ci.yml)

![VoxPilot banner — experimental, not low-latency, AGPL-3.0-only](docs/social-preview.png)

[Why VoxPilot](#why-voxpilot) · [Install](#install) · [Voice cloning](#voice-cloning-voxforge--voxpilot) · [Screenshots](#screenshots) · [Hardware & latency](#hardware-and-latency) · [Optimization](#optimization-and-lightweightness) · [FAQ](#faq)

</div>

---

## Experimental: read this first

VoxPilot is built for quiet, personal conversations and narration with cloned voices — including voices of people who are no longer alive. It is **not a real-time or low-latency product**, and the project does not claim to be one.

- **Expect delays.** Local cloned speech can take **seconds to tens of seconds per sentence** and **a minute or more** to load a model cold. On the reference 4 GB GTX 1650 host, an OmniVoice voice reply took **~16 s to first audio and ~32 s to complete**; a two-sentence typed reply took **~51–57 s**.
- **Choose a path that matches your hardware.** For quicker back-and-forth, use short replies with a CPU-streaming voice (for example Pocket TTS Multilingual) or an explicitly enabled Edge preset — these are faster but are not your imported clone (and Pocket's Malayalam quality is weak). Local cloned conversation on a 4 GB GPU is best treated as experimental narration or asynchronous messaging. Faster CUDA GPUs are expected to bring local cloning down substantially; VoxPilot shows **unmeasured, hardware-scaled estimate bands** for 8 GB+ cards rather than measured promises, and does not promise real-time latency on any GPU.
- **Cloning happens in VoxForge, not here.** VoxPilot imports portable `.voxpersona` bundles exported by [VoxForge](https://github.com/AMG555/VoxForge), stores them locally, and speaks them without VoxForge running. There is **no in-app microphone cloning** and no live VoxForge dependency.
- **Nothing large downloads automatically.** The repo and installer ship code only. Speech model weights are opt-in from **Settings → Engines**, and remote speech stays **off** until you explicitly enable it.
- **Cloned audio is sensitive.** Only clone voices you own or have clear permission to use, and be transparent with listeners. See [Consent and care](docs/voice-cloning-voxforge.md#consent-and-care).

**Detailed guides:** [Install](docs/install.md) · [VoxForge voice cloning → VoxPilot](docs/voice-cloning-voxforge.md) · [Hardware and latency](docs/hardware-and-latency.md) · [Optimization and lightweightness](docs/optimization.md)

---

## Why VoxPilot

- **Cloned voices you own locally.** Create, refine, blend, and export a `.voxpersona` bundle in VoxForge (Voice Lab → **Clone Profile** → **Export Persona**). Drop it into VoxPilot's **Voice Library** and use it for chat replies, Voice Call, or arbitrary-text narration in **Speech Studio** and `POST /api/tts` with WAV download.
- **Bring any text LLM brain.** Add multiple providers in **Settings → Models** — Ollama, LM Studio, vLLM, OpenRouter, or a standard `/v1/chat/completions` or `/v1/messages` endpoint — with connection tests, model discovery, per-conversation overrides, and 1-click presets. API keys are encrypted server-side and never returned to the browser.
- **Optional local speech pipeline.** Silero VAD, Faster-Whisper STT, web search, and open-weight local TTS run on your hardware with **no per-minute speech API fees** (electricity and hardware aside). You pay only for optional external text-LLM tokens, or run a local model.
- **Multilingual routing with visible fallback.** One target language is resolved per turn (explicit language pill → STT language → typed script hint → conversation `last_language` → default `en-US`). Cloned voices route to a compatible local clone engine when available; otherwise the router falls back to a language-matched preset and shows a **Fallback voice** badge with the reason. `strict` mode blocks substitution instead.
- **Remote speech is opt-in and never clones.** Edge TTS preset voices and OpenAI-compatible STT rescue / TTS endpoints are disabled by default and require explicit consent. They are preset/fallback only and never receive `.voxpersona` reference audio. Edge TTS cannot clone voices.
- **Real hardware detection and on-demand installer.** VoxPilot probes CPU, RAM, CUDA/MPS, VRAM, and SIMD, assigns one of four tiers (no fabricated GPUs), and shows a **Latency estimate (experimental)** panel plus engine status, languages, licenses, and sizes. Weight downloads are explicit, SHA-256 verified, and cancellable.
- **Practical personal-app features.** Chat with markdown and code copy, day-grouped conversations, web search with citations, Markdown/JSON export, per-conversation persona prompts, rolling memory compaction, latency diagnostics, and an installable PWA with a full-screen Voice Orb for voice calls.
- **Capability-gated vision.** Attach up to 4 images per turn (file picker, camera, or paste). Live screen share and live Voice Call camera frames activate **only** when the active model is verified `supports_vision === true`; live frames stay in session RAM (30 s TTL), are never persisted unless you click **Pin**, and auto-stop when switching to a non-vision model.

---

## Screenshots

All screenshots below are from the current UI and local verification runs. Chat and Speech Studio examples use the imported `tstclone222` voice with local OmniVoice synthesis on the verification host.

| Welcome — honest experimental notice | Chat with an imported cloned voice |
| --- | --- |
| ![VoxPilot welcome screen](docs/screenshots/voxpilot-01-welcome.png) | ![VoxPilot chat with cloned voice](docs/screenshots/voxpilot-05-chat.png) |

| Voice Library & `.voxpersona` import | Speech Studio — arbitrary text → WAV |
| --- | --- |
| ![VoxPilot Voice Library](docs/screenshots/voxpilot-02-voice-library.png) | ![VoxPilot Speech Studio](docs/screenshots/voxpilot-04-tts-studio.png) |

| Imported cloned voices | Settings → Engines & latency estimates |
| --- | --- |
| ![VoxPilot cloned voices](docs/screenshots/voxpilot-03-cloned-voices.png) | ![VoxPilot settings engines](docs/screenshots/voxpilot-06-settings-engines.png) |

The chat footer in the screenshot reflects that verification conversation's live route/model/search metadata. The imported clone above is marked **Clone ready**, and Speech Studio marks its output **Cloned voice · omnivoice · ml-IN · On-device synthesis**.

---

## Install

**Requirements:** Python 3.11+ and Node.js 18+ (LTS) on the machine running the installer. If one is missing, the Windows and macOS/Linux installers can offer to install it — `winget` on Windows, Homebrew or `apt-get`/`dnf`/`pacman`/`zypper` on macOS/Linux — or opt in up front with `-InstallPrereqs` / `--install-prereqs`. There are **no published prebuilt binaries yet** — the one-click flows download the repository source and build locally. Cloning model weights are not downloaded by the installer and are installed later from **Settings → Engines**.

### Single-click from a checkout (recommended)

| Platform | Install (double-click) | Start later | Notes |
| --- | --- | --- | --- |
| **Windows** | `Install VoxPilot.bat` | `Start VoxPilot.bat` or Desktop/Start Menu **VoxPilot** | Creates `backend\.venv`, installs `backend[speech,edge]`, builds the PWA, copies `.env.example` → `.env` if missing, creates shortcuts, starts VoxPilot |
| **macOS** | `Install VoxPilot.command` | `Start VoxPilot.command` or Desktop `VoxPilot.command` | If Gatekeeper blocks it, right-click → **Open** (or run `chmod +x` / clear quarantine once) |
| **Linux** | `bash scripts/install.sh` | `voxpilot` (if `~/.local/bin` is on `PATH`), app menu, Desktop launcher, or `bash scripts/start.sh` | Creates the CLI wrapper and `.desktop` launchers when possible |

After install, VoxPilot listens on `http://127.0.0.1:8000` and opens in your browser. The backend serves the built `frontend/dist` UI, so no separate frontend server is needed. If `VOXPILOT_PORT` is already serving a healthy VoxPilot, the start scripts just open the browser; if another program holds the port, they stop with a clear error.

> `.command` files are a macOS convenience; on Linux run `bash scripts/install.sh` from a terminal. Debian/Ubuntu may need `sudo apt install python3-venv` first.
>
> Missing Python or Node.js? In an interactive window the installer can ask before using `winget`, Homebrew, or your Linux package manager. For unattended runs, pass `-InstallPrereqs` (Windows) or `--install-prereqs` (macOS/Linux); otherwise it stops with copy-paste manual instructions.

### Uninstall later

Double-click `Uninstall VoxPilot.bat` (Windows) or `Uninstall VoxPilot.command` (macOS), or run `bash scripts/uninstall.sh` on Linux.

- Default: stops the matching VoxPilot process, removes shortcuts it owns, and deletes generated runtime/build files. In a source checkout the source tree, `.env`, and `backend/data` stay. In a remote install the program files are removed and only `.env`, `backend/data`, and a hidden marker remain.
- Full removal: add `-PurgeData` (Windows) or `--purge-data` (macOS/Linux) to also delete `.env` and local data inside the install folder. If the data folder is a custom `VOXPILOT_DATA_DIR` outside the install folder, it is **never** deleted automatically; the uninstaller prints its path.
- Remote installs use the same flags via `irm .../scripts/uninstall.ps1` / `curl .../scripts/uninstall.sh` (see [docs/install.md](docs/install.md#uninstall)).

### Remote one-line install (downloads source from GitHub)

**Windows (PowerShell):**

```powershell
irm https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/install.ps1 | iex
```

Installs to `%LOCALAPPDATA%\Programs\VoxPilot` by default.

**macOS / Linux:**

```bash
curl -fsSL https://raw.githubusercontent.com/AMG555/VoxPilot/main/scripts/install.sh | bash
```

Installs to `${XDG_DATA_HOME:-$HOME/.local/share}/VoxPilot` (usually `~/.local/share/VoxPilot`).

Both remote installers need Python 3.11+, Node.js 18+, and network access to PyPI, npm, and GitHub. They build locally; they do not verify a release signature. To opt into automatic prerequisite installation, run the Windows script with `-InstallPrereqs` or the Unix one-liner with `curl ... | bash -s -- --install-prereqs` (piped input is non-interactive, so the Unix installer does not prompt for it).

### Installer options

| Windows | macOS / Linux | Effect |
| --- | --- | --- |
| `-Minimal` | `--minimal` | Core backend only (no `faster-whisper`, `onnxruntime`, `kokoro-onnx`, `piper-tts`, `edge-tts`) |
| `-SkipFrontend` | `--skip-frontend` | Reuse an existing `frontend/dist` (fails if missing) |
| `-NoShortcuts` | `--no-shortcuts` | Do not create Desktop/Start Menu/application-menu launchers |
| `-NoLaunch` | `--no-launch` | Install only; do not start VoxPilot |
| `-InstallDir DIR` | env `VOXPILOT_INSTALL_DIR` | Target folder in remote-download mode |
| `-InstallPrereqs` | `--install-prereqs` | Try to install missing Python 3.11+ or Node.js 18+ with `winget` / Homebrew / `apt-get` / `dnf` / `pacman` / `zypper` |
| `-NoPrompt` | `--no-prompt` | Never ask before installing prerequisites; stop with manual instructions instead unless `-InstallPrereqs` / `--install-prereqs` was also passed |

Start-script browser opening can be suppressed with `-NoBrowser` (Windows) or `--no-browser` / `VOXPILOT_NO_BROWSER=1` on either platform.

Full walkthrough, update/uninstall/remote-purge commands, manual setup, and troubleshooting: **[docs/install.md](docs/install.md)**.

### Docker Compose (server + SearXNG + Caddy HTTPS for phones)

```bash
cp .env.example .env
# Edit .env: set LLM credentials and VOXPILOT_ACCESS_TOKEN before exposing it
docker compose up -d --build
```

- Multi-stage image: Node 22 builds the PWA, `python:3.11-slim` runs the backend with `backend[speech]` only. Cloning engines and Edge TTS are **not** baked into the default image.
- Data persists in `./data` mounted at `/data` (`VOXPILOT_DATA_DIR=/data`).
- Caddy serves `:443` with `tls internal` and reverse-proxies to `voxpilot:8000`. Browsers require **HTTPS** for microphone access (`getUserMedia`) outside `localhost` — use this Caddy setup, a TLS reverse proxy, or `tailscale serve https / http://127.0.0.1:8000`.

### After install: first run

1. **Settings → Models** — `LLM_*` env values seed an `env-default` provider on first start (default Ollama `http://localhost:11434/v1`, model `qwen3:8b`). Add/test providers and pick a default model.
2. **Settings → Engines** — inspect detected hardware, engine status, and latency estimates. Install only the weights you want.
3. **Voice Library** — import a `.voxpersona` bundle or select a built-in preset.
4. **Settings → Speech & Language** — failure/fallback policy, preferred engine, optional OmniVoice denoising-step speed/quality override, optional Edge TTS consent, optional remote STT rescue/TTS.
5. **Language pill** — leave `Auto` or choose a BCP-47 tag such as `ml-IN`.

To synthesize cloned voices, cloning runtimes are an additional opt-in step (`backend[cloning]` and/or upstream OmniVoice with CUDA PyTorch). See [Enable cloning engines](docs/install.md#enable-cloning-engines).

---

## Voice cloning (VoxForge → VoxPilot)

Voice creation lives entirely in **VoxForge**; VoxPilot is the runtime that speaks imported voices. Full step-by-step instructions, API calls, caveats, and troubleshooting are in **[Voice cloning with VoxForge → VoxPilot](docs/voice-cloning-voxforge.md)**.

| 1. Prepare & auto-clean in VoxForge | 2. Upload & Clone Profile | 3. Export `.voxpersona` |
| --- | --- | --- |
| ![VoxForge Voice Lab](docs/screenshots/voxforge-01-voice-lab.png) | ![VoxForge clone upload](docs/screenshots/voxforge-02-clone-upload.png) | ![VoxForge Export Persona](docs/screenshots/voxforge-03-export-persona.png) |

### Quick walkthrough

1. **Prepare a clean clip.** VoxForge accepts WAV, MP3, OGG, FLAC, or M4A; **10–30 seconds** of one person speaking naturally works best. **Auto-Clean** (`POST /v1/voices/clean` or the clone dialog button) is an 80 Hz high-pass, silence trim, and peak normalization preview; it is non-destructive — **Apply** swaps in the cleaned WAV and **Restore original** brings back the byte-identical original.
2. **Clone the voice in VoxForge.** Open **Voice Lab** → upload a clip → enter a **name** (and optionally a reference transcript and language) → **Clone Profile** (`POST /v1/voices/clone`).
   - **Neural cloning requires a ready, cloning-capable Python neural sidecar** (`scripts/neural_sidecar.py`). Without one, VoxForge fails closed rather than silently downgrading.
   - **Non-neural Tone Match** runs only if you explicitly pass `allow_tone_match: true`. It is VoxForge's Rust DSP chain over an **Edge TTS cloud relay** — it sends text over the network and is **not neural voice cloning**. Treat it as a sound-alike fallback, not a faithful clone.
3. **Export the bundle.** In Voice Lab, select the profile and click **Export Persona**, or call:

   ```bash
   curl -sS "http://localhost:8080/v1/voices/profiles/<profile-id>/export" \
     -o my-voice.voxpersona
   ```

   This returns a self-contained `.voxpersona` JSON bundle with metadata, prosody defaults, the acoustic embedding, and inline reference audio. (VoxForge also exposes `GET /v1/voices/{id}/export` for stored voice profiles; cloned profiles use the `/profiles/{id}/export` route.)

4. **Import into VoxPilot.** Open **Voice Library**, drop the `.voxpersona` file (or click **Choose .voxpersona file**), or call:

   ```bash
   curl -X POST http://127.0.0.1:8000/api/voices/import \
     -H "Authorization: Bearer $VOXPILOT_ACCESS_TOKEN" \
     -F "file=@my-voice.voxpersona"
   ```

   Omit the `Authorization` header when no access token is set. Both the canonical nested `PersonaBundle` envelope and the legacy flat shape are accepted; path-only bundles and unsupported `format_version` values are rejected. Uploads are capped at **25 MB** (HTTP 413). VoxPilot stores the voice under `<data_dir>/voices/<id>/`, normalizes `ref.wav` to 16-bit PCM, preserves metadata/embedding/up to 8 extra reference samples, and shows **Clone ready** or **Fallback only**.

5. **Speak with it.** Close VoxForge — VoxPilot has no runtime dependency on it. Use the voice in chat (**Read aloud**), **Voice Call**, or **Voice Library → Text to Speech Studio** (up to 4000 characters, language, rate 0.75–1.5×, **Play**, **Download WAV**).

### Arbitrary-text TTS API

`POST /api/tts` returns mono 16-bit PCM WAV (`audio/wav`, `Cache-Control: no-store`) using the same clone consent, routing, strict-mode, and fallback rules as chat turns.

```bash
curl -X POST http://127.0.0.1:8000/api/tts \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $VOXPILOT_ACCESS_TOKEN" \
  --data '{"text":"നമസ്കാരം, ഇത് ഒരു നറേഷൻ ആണ്.","voice_id":"<profile-id>","language":"ml-IN","rate":1.0}' \
  --output narration.wav -D -
```

- Request fields: `text` (required, ≤ 4000 characters), `voice_id` (optional, defaults to runtime default voice), `language` (optional BCP-47, defaults to voice language), `rate` (`0.75–1.5`, default `1.0`), `format` (`"wav"` only).
- Response headers: `X-VoxPilot-Requested-Voice`, `X-VoxPilot-Resolved-Voice`, `X-VoxPilot-Engine`, `X-VoxPilot-Voice-Mode`, `X-VoxPilot-Language`, `X-VoxPilot-Uses-Network`, `X-VoxPilot-Audio-Seconds`, and `X-VoxPilot-Fallback-Reason` when fallback audio was generated.
- Structured errors: `VOICE_NOT_FOUND` (404), validation (422), `VOICE_FALLBACK_BLOCKED` / `TTS_UNAVAILABLE` / `TTS_SYNTHESIS_FAILED` / `TTS_EMPTY_AUDIO` (503).
- Local engine synthesis is serialized per engine so concurrent WebSocket and HTTP requests do not race weights or exhaust 4 GB VRAM. Reference audio is never sent to Edge TTS or a remote TTS endpoint.

### Routing and fallback rules

- **Language resolution:** explicit pill/directive → STT language for voice turns (probability ≥ 0.5, not `und`) → typed script hint → conversation `last_language` → default `en-US`. The chip shows `{tag} · {source}`.
- **Clone priority:** compatible local clone engines first (for example OmniVoice/IndicF5 for `ml-IN`, Chatterbox Multilingual/OmniVoice for Arabic, Qwen3-TTS on supported languages, Chatterbox Nano/Pocket on CPU). Qwen3-TTS is never selected for Malayalam, Hindi, or Arabic.
- **Visible fallback:** matching local preset first (for example Piper `ml_IN-arjun-medium`), then Edge TTS if enabled, then configured remote TTS. Every fallback emits a `voice_route` event before audio and renders the requested/resolved voice, language, and reason. `VOICE_FALLBACK_MODE=strict` refuses substitution with `VOICE_FALLBACK_BLOCKED`.
- **Spoken-style guidance:** 69 language/dialect tags get natural conversational guidance (for example everyday Malayalam, polite `usted`/`vous`/`Sie` for `es-ES`/`fr-FR`/`de-DE`, no Latin letters in Hebrew, colloquial Cantonese for `zh-HK`/`yue-HK`, warm simplified Modern Standard Arabic for `ar-SA`). Non-default-language and voice-mode reminders are appended in-flight to the latest user message only; stored history stays clean.
- **OmniVoice dialect mapping:** regional Arabic tags map to dialect codes (`ar-EG → arz`, Gulf → `afb`, `ar-OM → acx`, Levant → `apc`, `ar-MA/EH → ary`, `ar-DZ → arq`, `ar-TN → aeb`, `ar-LY → ayl`, `ar-SD → apd`, `ar-IQ → acm`), `zh-HK`/`yue-HK → yue`, and English accent instructions are added only for explicit regional tags (`en-IN`, `en-GB`, `en-AU`, `en-CA`; `en-US` is omitted so the clone's own accent is not overridden).

### Remote speech boundaries

| Feature | Default | What leaves the host | Cloning? |
| --- | --- | --- | --- |
| **Edge TTS preset voices** | Off (`EDGE_TTS_ENABLED=false`); explicit consent toggle | Text of the reply to the remote Edge service | **Never** — presets only, 312 voices across 142 locales |
| **Remote STT rescue** | Off; configured in Settings → Speech & Language | Audio only for uncertain, empty, or unavailable local transcripts above the minimum duration | n/a — confident local transcripts stay local |
| **OpenAI-compatible remote TTS** | Off; configured in Settings → Speech & Language | Text of the reply to your configured endpoint | **Never** — preset/fallback only; responses capped at 20 MB |

Remote STT rescue failures keep the local transcript when available and emit a notice. Some locales have no Edge voice (for example `pa-IN` returns `TTS_UNAVAILABLE`), and upstream stalls/timeouts surface as explicit notices rather than silence.

---

## Hardware and latency

VoxPilot probes real hardware and shows the four-tier profile plus an experimental latency panel in **Settings → Engines**. Full methodology and engine catalog: **[docs/hardware-and-latency.md](docs/hardware-and-latency.md)**.

| Tier | Host criteria (first match wins) | Local STT placement | Local TTS device | Recommended preset | Recommended clone |
| --- | --- | --- | --- | --- | --- |
| **Tier 1 Minimal** | Below Tier 2 | CPU `base` | CPU | Piper | None recommended (optional Edge/remote presets) |
| **Tier 2 Standard** | AVX2/NEON CPU or ≥ 6144 MB RAM | CPU `small` | CPU | Kokoro | Chatterbox Nano |
| **Tier 3 Pro** | CUDA/MPS GPU with ≥ 4096 MB effective VRAM, or ≥ 12288 MB RAM | CPU `small` | GPU when present, else CPU | Kokoro | Qwen3-TTS |
| **Tier 4 Enterprise** | CUDA/MPS GPU with ≥ 8192 MB effective VRAM **and** ≥ 16384 MB RAM | GPU `large-v3-turbo` | GPU | Kokoro | Qwen3-TTS |

Tier 3 deliberately keeps STT on CPU `small` (int8) so cloned TTS fits in 4 GB VRAM — do not change that default unless you have measured headroom. Tier defaults can be overridden with `STT_ENGINE`, `STT_MODEL`, `STT_DEVICE`, and `TTS_ENGINE`.

### What to expect on your hardware

| Hardware / path | Honest expectation |
| --- | --- |
| **4 GB GTX 1650 (measured reference)** | Local OmniVoice clone: **~15–19 s to first audio / ~29–36 s complete** for a ~3 s reply; **~25–33 s / ~48–59 s** for an 11–13 s two-sentence reply; **~60–100 s** cold load. Experimental narration/asynchronous pace, not rapid conversation. |
| **6–8 GB CUDA GPU (estimated)** | Scaled roughly to **~12–15 s / ~23–29 s** first/complete for a ~3 s reply; **~20–26 s / ~38–47 s** for an 11–13 s reply. Unmeasured hardware-class scaling. |
| **8–12 GB CUDA GPU (estimated)** | Scaled roughly to **~9–11.4 s / ~17.4–21.6 s** for a ~3 s reply; **~15–19.8 s / ~28.8–35.4 s** for an 11–13 s reply. Unmeasured; high-end cards in this class may be faster. |
| **12–16 GB CUDA GPU (estimated)** | Scaled band **~6–11.4 s / ~11.6–21.6 s** for a ~3 s reply; **~10–19.8 s / ~19.2–35.4 s** for an 11–13 s reply. Wide unmeasured estimate; VRAM size is not a compute benchmark. |
| **16 GB+ CUDA GPU (estimated)** | Scaled band **~4.5–9.5 s / ~8.7–18 s** for a ~3 s reply; **~7.5–16.5 s / ~14.4–29.5 s** for an 11–13 s reply; **~18–50 s** cold load. Fast tensor-core cards may be much faster than this wide band, lower-tier 16 GB cards may be slower; **no high-end GPU has been benchmarked here** and local cloning is not promised to be real-time. Check **Settings → Diagnostics** on your own card. |
| **CPU streaming voice (measured reference)** | Pocket TTS Multilingual: **~2.0–3.2 s** first audio / **~3.0–5.0 s** complete for a short voice turn, **~2.0–3.8 s / ~9–15 s** for a longer typed reply; **~12–22 s** cold. Not a clone; weak Malayalam quality. Kokoro/Piper are lighter presets but were not timed here. |
| **Edge TTS preset (network, opt-in)** | Median **~2.5 s** first audio / **~5.2 s** complete in measured runs, network-dependent with observed stalls up to ~15 s. Never clones; text leaves the host. |

**Speed/quality lever (opt-in):** **Settings → Speech & Language → OmniVoice Clone Speed** (or `OMNIVOICE_NUM_STEP=0` seed) lets you set OmniVoice denoising steps. **0 = each bundle's default** (the verification bundle uses 24; fallback 16). An override must be **4–64**. Lower steps cut warm synthesis time roughly in proportion — a single-prompt 4 GB GTX 1650 probe measured ~10.2 s at 24 steps vs ~4.3 s at 12 steps for one 55-character sentence (direct synthesis only) — but may degrade voice similarity, prosody, or stability. This tradeoff is **not listener-validated**, applies to all OmniVoice voices, and does not make non-streaming synthesis real-time.

### Measured reference numbers

Reference host: 12-core AVX2 CPU, ~16 GB RAM, NVIDIA GTX 1650 4 GB (Tier 3 Pro), remote text LLM (first token ~1.7–3.2 s), imported `tstclone222` clone. These are reference points, not promises; browser/audio-device latency is excluded.

| Path | First audio | Complete | Notes |
| --- | --- | --- | --- |
| Local clone — OmniVoice, voice turn (~3 s reply) | **~16.4 s** | **~32.2 s** | Non-streaming; 2 sentence chunks; after VAD turn end |
| Local clone — OmniVoice, short Malayalam `ശരി` | **~9.2 s** | **~10.1 s** | Warm |
| Local clone — OmniVoice, typed 11–13 s reply | **27–31 s** | **51.5–56.6 s** | 2 chunks; 17-turn voice call averaged ~28.8–40.9 s/turn |
| Local clone — cold load | **~67–100 s** | — | First use after backend restart |
| CPU streaming — Pocket TTS Multilingual | **0.3–0.5 s** first chunk | **~2.0 s** for 3.2 s audio | Warm; cold ~16.9 s; weaker Malayalam quality — see caveat below |
| Optional Edge TTS preset (enabled, network) | median **2.53 s** | median **5.23 s** | 5 real-LLM prompts; best pooled first audio 1.74 s; disabled by default |

- **TTS generation dominates** local clone latency; VAD, playback scheduling, and LLM time are small by comparison. OmniVoice waits for a whole sentence before producing audio.
- **Pocket TTS Multilingual quality caveat:** community 6-layer CPU finetune (~418 MiB, CC-BY-4.0, 7 languages including Malayalam). Its documentation reports weaker Malayalam quality and a listener check found its Malayalam output did not match the imported clone. VoxPilot routes `ml-IN` clones to OmniVoice/IndicF5 by default; Pocket remains an explicit option.
- **Estimator (`GET /api/system/hardware`):** `latency_estimates` includes `local_clone_gpu` (GPU hosts), `local_clone_cpu` (CPU-only hosts), `local_preset_cpu`, and `edge_preset`, each with voice/text first-audio and complete ranges, cold-start add-on, assumptions, and source notes. `basis` is `measured_reference` (matches calibrated class), `hardware_scaled` (scaled roughly from another class), or `network_dependent`. The panel is labeled **Latency estimate (experimental)** and **not real-time**.
- **Hardware scaling factors:** CUDA clone 16 GB+ VRAM uses a wide `0.3–0.5` band, 12–16 GB `0.4–0.6`, 8–12 GB `0.6`, 6–8 GB `0.8`, 4–6 GB `1.0` (calibrated class, `measured_reference`), < 4 GB `1.6`; Apple MPS `0.85` at ≥ 16 GB RAM else `1.1`; CPU ≥ 8 cores + SIMD `1.0`, ≥ 4 cores `1.2`, else `1.6`. All non-4 GB CUDA factors are **rough, unmeasured VRAM-class estimates**, not GPU compute benchmarks.
- **No physical microphone or audio output was available on the verification host** — the voice-turn number used real-time paced fake speech and mock STT. Real microphone capture, real Faster-Whisper inference, remote STT rescue latency, and real audio-device output latency were not measured end-to-end.

---

## Speech engines

The catalog has 12 entries; all weights are opt-in and installed from **Settings → Engines** (HTTPS + SHA-256 allowlist, hardware/disk checks, progress, cancellation, optional restricted-license acknowledgment). Gated engines show manual upstream instructions. **VoxPilot never downloads weights automatically and the installer never runs `pip` or shell commands.**

| Category | Engines | Highlights |
| --- | --- | --- |
| **Local presets** | Piper, Kokoro 82M | Piper: 124 MB, `en-US` + `ml-IN` (incl. `ml_IN-arjun-medium`), CPU; Kokoro: 337 MB, 9 locales, Apache-2.0 |
| **Local cloning** | Pocket TTS, Pocket TTS Multilingual, Chatterbox Nano / Turbo / Multilingual, Qwen3-TTS 0.6B Base, IndicF5, OmniVoice | 7 clone engines covering English CPU, Indic languages, 23-language Chatterbox, 10-language Qwen3, wildcard-language OmniVoice; weights 225 MB–3.1 GB |
| **Remote (off by default)** | Edge TTS, OpenAI-compatible TTS | Edge: 312 preset voices / 142 locales, explicit consent; OpenAI-compatible: configured endpoint, 20 MB response cap; neither can clone |

Notable boundaries:

- **OmniVoice** weights are **CC-BY-NC (non-commercial)** and restricted: explicit acknowledgment is required before install or routing (persisted via the UI or `POST /api/engines/{id}/acknowledge`). Practical use needs CUDA 4 GB+ VRAM; CPU synthesis was unusable in testing.
- **IndicF5** (MIT model card, F5-TTS derivative provenance) and legacy **Pocket TTS** cloning weights are gated upstream.
- **Chatterbox Multilingual** (MIT) upstream was archived in Aug 2026; it has no Malayalam.
- **Pocket TTS Multilingual** is non-gated, shares the `pocket-tts` runtime, and streams on CPU.
- Every card shows status (`ready`, `missing_package`, `weights_missing`, `not_supported`, `restricted_ack_required`, `remote_disabled`), languages, minimum tier/VRAM, license, and size. Missing Python packages show the matching `pip install -e ".[extra]"` hint.

Full engine table with licenses and language lists: [docs/hardware-and-latency.md § Engine catalog](docs/hardware-and-latency.md#4-engine-catalog).

---

## Optimization and lightweightness

VoxPilot is optimized to install cleanly on ordinary machines and to avoid wasting bandwidth, memory, or avoidable latency — not to pretend local cloning is instantaneous. Details and measurements: **[docs/optimization.md](docs/optimization.md)**.

- **No weights in the repo or base install.** Core backend + optional extras keep the default download small: `[speech]` adds CPU speech packages, `[edge]` adds Edge TTS + decoding, and `[cloning]` is separate and opt-in. Docker default image installs `[speech]` only.
- **Single process, prebuilt PWA.** One FastAPI/uvicorn process handles REST, a single `/ws` binary/JSON WebSocket, SQLite WAL, and engine orchestration. No Redis, queue, Node runtime, or separate frontend server is needed after install.
- **Measured frontend build:** initial JS **~428 kB raw / ~132 kB gzip** (`index` 85.93 kB, `react-vendor` 319.33 kB, `icons` 22.94 kB) plus CSS **39.99 kB raw / 7.48 kB gzip**; initial JS+CSS **468.19 kB raw / 139.47 kB gzip**. Deferred chunks load on demand: `MarkdownContent` 169.03 kB / 51.53 kB gzip, `SettingsModal` 72.25 kB / 14.31 kB gzip, `VoiceLibraryModal` 16.99 kB / 5.11 kB gzip, `VoiceOrbOverlay` 10.25 kB / 3.48 kB gzip. All JS chunks total ~696.7 kB raw / ~206.4 kB gzip. The PWA service worker precaches 13 entries (~725.26 KiB) for offline shell use.
- **Lazy-markdown fix:** the old object-form `manualChunks` pulled `react/jsx-runtime` into the markdown chunk, so startup statically imported the 169 kB markdown chunk. The function-form config now assigns only React/Redux modules to `react-vendor` and Lucide to `icons`; the rebuilt startup graph imports only `react-vendor`, while markdown stays behind `React.lazy`/`import()` (about 51.5 kB gzip removed from first load).
- **Speech/pipeline work:** pooled Edge TTS WebSocket reuse + prewarm during LLM thinking; OmniVoice fast decoder (CUDA-graph-cached unconditioned forward, throughput-probed fp32 on GTX 1650, bundle `num_step` default 24 with opt-in speed/quality override, tokenizer CPU offload on 4 GB cards, automatic 3–10 s prompt-conditioning slice without mutating the stored bundle); CPU-streaming Pocket TTS Multilingual; engine-aware sentence chunking; per-engine synthesis serialization; generalized prewarm; `VAD_SILENCE_MS=320` (down from 420 ms); `AudioContext({ latencyHint: 'interactive' })` with first-chunk scheduling at +5 ms; sanitized remote response caps and SSRF checks on every `fetch_page` redirect hop.
- **Why no new Rust:** latency is dominated by Python/CUDA TTS model inference (9–56 s) while the Python HTTP/WebSocket/SQLite layer is milliseconds. Speech engines are Python packages; a Rust orchestrator would still drive Python workers or drop engines, adding packaging cost for no measured latency win. The frontend is already small and static. VoxForge keeps Rust where it pays off (native DSP/studio) and remains only an export-time tool. Revisit Rust only after a concrete, benchmarked bottleneck appears.

---

## Architecture

![VoxPilot architecture diagram](docs/architecture.svg)

```text
Phone / Desktop Browser PWA (React 19 + Redux Toolkit + RTK Query + AudioWorklet)
   │  HTTPS + single binary/JSON WebSocket (/ws) + REST
   ▼
VoxPilot Backend (FastAPI + SQLite WAL, user_version 4)
   ├── Silero VAD + Pre-roll Ring Buffer + Barge-in Gate (320 ms default end of turn)
   ├── STT Registry (Faster-Whisper local + opt-in remote rescue)
   ├── Language Resolver (explicit directive → STT language → script hint → conversation → default)
   ├── LLM Registry & Orchestrator (OpenAI-compatible / Anthropic + tool loop + web search)
   ├── Live Frame Guard (RAM-only, 30 s TTL, supports_vision === true only)
   ├── TTS Capability Router (clone → matching local preset → opt-in Edge → remote TTS, visible fallback)
   ├── Encrypted Vault (Fernet) + SQLite (conversations, messages, citations, voices, providers, settings)
   └── On-Demand Engine Installer (allowlist + SHA-256, cancellable, 4 hardware tiers, no auto-downloads)
```

- **WebSocket:** binary frame tags `0x01` (client PCM16 capture) and `0x02` (server PCM16 audio); JSON frames carry turn/event metadata. Barge-in uses sustained speech above `VAD_BARGE_THRESHOLD` and drops audio from interrupted turns.
- **Web search:** SearXNG when configured, plus Brave/Tavily API keys and a built-in HTML search fallback; `fetch_page` validates scheme, hostname, and async-resolved IPs on every redirect hop (blocks loopback, RFC1918, link-local, metadata, `.local`/`.internal`).
- **Vision:** static attachments reject `supports_vision = false`; live screen/camera is stricter and requires `supports_vision === true` (blocks both `false` and unknown/`null`). Frames are never persisted unless pinned, and never go to STT/TTS/Edge/remote speech.
- **Database migrations:** idempotent `PRAGMA user_version` migrations (`1 → 4`) run in place: V2 adds provider/model routing, language state, voice routes, secrets, install jobs; V3 adds `messages.attachments_json` and `llm_models.supports_vision`; V4 adds `conversations.system_prompt`. Existing V1 data and `.voxpersona` bundles remain compatible.

### Key API surface

| Area | Endpoints |
| --- | --- |
| System | `GET /api/system/health` (open), `/api/system/info`, `/api/system/hardware` |
| Settings & providers | `GET`/`PATCH /api/settings`, `GET /api/settings/llm` (`PUT`), `/api/providers` CRUD + `/test` + `/models/refresh` + model add/patch, `GET /api/models` |
| Engines | `GET /api/engines`, `GET`/`POST /api/engines/jobs/{job_id}` (+ `/cancel`), `POST /api/engines/{engine_id}/acknowledge`, `POST /api/engines/{engine_id}/install` (202) |
| Voices & TTS | `GET /api/voices`, `POST /api/voices/import` (201; multipart `file` or JSON), `DELETE /api/voices/{id}`, `POST /api/voices/{id}/preview`, `POST /api/tts` (WAV) |
| Conversations | `GET`/`POST /api/conversations`, `GET`/`PATCH`/`DELETE /api/conversations/{id}`, `GET /api/conversations/{id}/export` |
| Realtime | `WS /ws` (optional `?token=` when access token is set) |

### Configuration and security

- `.env.example` covers host/port/data dir, access token, CORS origins, LLM provider/model/pricing, web search, STT/TTS defaults, VAD thresholds and silence timeout, secret key, language directive, fallback mode, and Edge TTS consent.
- **Runtime settings live in SQLite `app_settings`** and win after first start. LLM/remote speech API keys are encrypted with Fernet (`VOXPILOT_SECRET_KEY` or generated `<data_dir>/.voxpilot.key`) and exposed only as write-only inputs / `has_api_key` flags — never returned by APIs, logged, or bundled into the frontend.
- **Access control:** empty `VOXPILOT_ACCESS_TOKEN` leaves the API open for local loopback/dev. When set, REST requires `Authorization: Bearer <token>` or `x-access-token`; the WebSocket appends `?token=`; `/api/system/health` stays open. Set a token whenever exposing VoxPilot beyond loopback.
- **Data directory:** default `VOXPILOT_DATA_DIR=./data` resolves relative to the backend working directory (`backend/data/` under the launchers): SQLite WAL database, `<data_dir>/.voxpilot.key`, `voices/<id>/ref.wav`, and downloaded `models/`. The uninstaller keeps this folder by default unless you pass `-PurgeData` / `--purge-data`; custom paths outside the install folder are never deleted automatically.
- **Upload caps:** `.voxpersona` 25 MB (413), images 4 × 4 MB / 8 MB total with magic-byte checks, remote TTS responses 20 MB.
- See [SECURITY.md](SECURITY.md) for the full security boundary list.

---

## Verification

Run checks from the right directory (backend config lives in `backend/pyproject.toml`):

```powershell
# Backend — from backend/
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app

# Frontend — from frontend/
npm run typecheck
npm run lint
npm test
npm run build
```

```bash
# macOS / Linux backend commands — from backend/
./.venv/bin/python -m pytest -q
./.venv/bin/python -m ruff check app tests
./.venv/bin/python -m mypy app
```

### Verification status and honest gaps

- Automated backend and frontend tests, backend lint/typecheck, and the production frontend build pass on the clean working tree.
- Live browser checks cover welcome, Voice Library, Speech Studio, chat, and Settings → Engines with **0 console errors/warnings**; screenshots in this README come from those runs.
- The Windows installer was executed on a fresh temporary copy on Windows PowerShell 5.1 (install, UI build, `.env` creation, health/UI/manifest/hardware endpoints). macOS/Linux shell scripts passed `bash -n` only — **no macOS/Linux host was available to execute them**.
- The verification host had **no physical microphone or audio output**. Voice-call checks used a fake test microphone and mock STT; real mic capture, real Faster-Whisper inference, and audio-device output latency were not measured end-to-end.
- No human listener evaluation of every engine/language pair was possible. Automated checks confirm routing, WAV/PCM validity, headers, and non-silent audio; perceived similarity depends on reference clip, engine, weights, language, and hardware.
- Only the 12-core AVX2 / 4 GB GTX 1650 class was calibrated directly; other hardware tiers are estimated by documented scaling factors. See [docs/hardware-and-latency.md § Verification gaps](docs/hardware-and-latency.md#8-verification-gaps).

---

## FAQ

**Is VoxPilot real-time or low-latency?**
No. It is explicitly experimental. Local cloned speech can take seconds to tens of seconds per sentence and a minute or more to load cold. Short CPU streaming voices, presets, and opt-in remote presets are faster, but they are not the local clone path.

**Does VoxPilot require VoxForge to stay running?**
No. Create/export the `.voxpersona` bundle in VoxForge, import it into VoxPilot, and close VoxForge. VoxPilot stores and speaks the imported voice locally with no runtime VoxForge dependency. There is no in-app mic cloning.

**How much does speech cost per minute?**
Local STT, VAD, web search, and local TTS have **no per-minute API fees** — you pay for your hardware/electricity and optional external text-LLM tokens (or run a local LLM). Optional remote Edge TTS / STT rescue / remote TTS have their own provider terms and stay off until you enable them.

**Does Edge TTS clone my voice?**
No. Edge TTS is an optional preset provider (312 voices across 142 locales), disabled by default, requiring explicit consent because reply text leaves the host. It cannot clone and never receives `.voxpersona` reference audio.

**Why does my cloned voice show "Fallback only"?**
No compatible clone engine is installed/ready for that voice's language. Open **Settings → Engines** to check `missing_package`, `weights_missing`, `restricted_ack_required`, or `not_supported`, install the needed runtime/weights, and acknowledge any restricted license (OmniVoice). Or set fallback mode to `strict` if you prefer failure over substitution.

**Can every model see my screen or camera?**
No. Static images reject models marked `supports_vision = false`. Live screen sharing and live Voice Call camera streaming activate only when the active model is verified `supports_vision === true` (use the **Test vision** probe in Settings → Models). Live frames live in session RAM (30 s TTL), are never persisted unless pinned, and auto-stop when switching to a non-vision model.

**Does microphone capture work on phones?**
Yes, as a mobile PWA over **HTTPS**. Browsers block `getUserMedia` on plain HTTP outside `localhost`; use the Docker Compose Caddy setup, a TLS reverse proxy, or `tailscale serve https / http://127.0.0.1:8000`.

**Do API keys leak to the browser?**
No. Keys are encrypted in SQLite via Fernet and exposed only as write-only inputs and `has_api_key` flags. They are never returned by APIs, logged, or bundled into the frontend build.

**Why doesn't the project use Rust for the backend?**
The measured bottleneck is Python/CUDA TTS inference, not request handling. See [Optimization and lightweightness § Why no new Rust](docs/optimization.md#4-why-no-new-rust-code).

---

## Roadmap

- **V1:** self-hosted voice/chat PWA with standalone `.voxpersona` import, local speech engines, and web search.
- **V2:** provider-agnostic LLM registry + picker, language pipeline, multilingual TTS/STT routing with visible fallback, optional Edge TTS and OpenAI-compatible speech endpoints, four-tier hardware profile, on-demand weight installer. See [SPEC-V2.md](SPEC-V2.md).
- **V3 (Slices 1–2):** optional vision image input, 1-click vision probe, capability-gated live screen share and Voice Call camera (RAM-only frames + Pin), image history windowing, rolling memory compaction, per-conversation persona prompts, Markdown/JSON export, provider presets, diagnostics, CI, latency estimator. See [SPEC-V3.md](SPEC-V3.md) and [tasks/todo-v3.md](tasks/todo-v3.md).
- **Beyond V3 Slice 2:** native mobile wrapper, wake-word detection, multi-tenant auth, distributed GPU workers, UI-loaded third-party engine plugins, and message editing/branching trees — not implemented yet.

---

## Third-party licenses and optional extras

VoxPilot is licensed under **AGPL-3.0-only**. Optional engines, packages, and model weights carry their own terms; **Settings → Engines** shows each engine's license before installation.

- Required core uses `cryptography` (Apache-2.0 / BSD) for the Fernet vault.
- `[speech]` installs Faster-Whisper/CT2, ONNX Runtime, Kokoro-ONNX, and Piper; `[cloning]` installs Pocket TTS, Chatterbox, Qwen3-TTS, and soundfile; OmniVoice's Python package is installed separately upstream. Each ships under its own license.
- `[edge]` adds `edge-tts` (`LGPL-3.0-only AND MIT`) and `soundfile` (BSD-3-Clause, bundles libsndfile under LGPL-2.1). Review terms before redistributing a bundled build.
- Model weights: OmniVoice weights are **CC-BY-NC** and require explicit acknowledgment; IndicF5 and legacy Pocket TTS cloning weights are gated upstream; Pocket TTS Multilingual weights are CC-BY-4.0; Piper voices carry MIT/model-card terms while the Piper runtime is GPL-3.0-or-later. VoxPilot does not redistribute weights.
- VoxForge is a separate AGPL-3.0-only project used only to create/export `.voxpersona` bundles.

Review the licenses of any optional engine or weight before deploying VoxPilot as a network service.

---

## License

Licensed under the **GNU Affero General Public License v3.0 only** (`AGPL-3.0-only`). See [LICENSE](LICENSE).

Release history and version notes: [CHANGELOG.md](CHANGELOG.md).

If you run a modified version of VoxPilot as a network service, AGPL-3.0 requires you to make the corresponding source code available to its users.
