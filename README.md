<div align="center">

# VoxPilot

**Self-hosted, provider-agnostic real-time AI voice &amp; chat agent for web and mobile.**

*Your server. Your model. Your voice.*

[![License: AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB.svg)](backend/pyproject.toml)
[![React 19 + PWA](https://img.shields.io/badge/frontend-React%2019%20PWA-38bdf8.svg)](frontend/package.json)
[![Speech Cost: $0/min](https://img.shields.io/badge/local%20speech-%240.00%2Fmin-34d399.svg)](#hardware-tiers)
[![CI](https://github.com/AMG555/VoxPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/AMG555/VoxPilot/actions/workflows/ci.yml)

![VoxPilot Banner](docs/social-preview.png)

[Why VoxPilot](#why-voxpilot) · [Architecture](#architecture) · [Screenshots](#screenshots) · [Quick Start](#quick-start) · [Hardware Tiers](#hardware-tiers) · [FAQ](#faq)

</div>

Speak with any cloned voice imported from [VoxForge](https://github.com/AMG555/VoxForge), run open-weight STT and TTS locally at **$0/min speech cost**, share your screen safely with vision-verified models, and connect any text LLM brain (`Ollama`, `LM Studio`, `vLLM`, `OpenRouter`, standard `/v1/chat/completions`, or Anthropic `/v1/messages`) with live web search and instant barge-in interruption.

---

## Why VoxPilot

- **Model freedom**: add multiple LLM providers in Settings → Models, discover or manually enter models, test connections, and pick a global default or a per-conversation override from the top-bar picker. API keys stay server-side and encrypted; they are never returned by the API or bundled into the frontend.
- **Standalone cloned voices (`.voxpersona`)**: create and refine a voice once in **VoxForge**, export its `.voxpersona` bundle, and import it into VoxPilot. Cloning stays in VoxForge — VoxPilot has no in-app mic cloning and no runtime VoxForge dependency.
- **$0/min speech infrastructure**: Voice Activity Detection (`Silero VAD`), Speech-to-Text (`Faster-Whisper`), Web Search (`SearXNG` or built-in HTML search), and local TTS (`Pocket TTS`, `Chatterbox`, `Qwen3-TTS`, `OmniVoice`, `IndicF5`, `Kokoro-82M`, `Piper`) run on your own hardware. You only pay (or self-host free with Ollama) for text LLM tokens.
- **Multilingual routing with visible fallback**: script detection and BCP-47 language directives resolve one target language per turn for the LLM prompt and TTS. Cloned voices route to a compatible clone engine when installed; otherwise the router falls back to a language/gender-matched preset and shows a fallback banner with the requested/resolved voice, language, and reason. `strict` mode blocks substitution instead.
- **Optional remote speech, off by default**: Edge TTS preset voices and OpenAI-compatible STT rescue / TTS endpoints can be enabled explicitly in Settings → Speech & Language with privacy disclosures. Remote services are preset/fallback only and never receive `.voxpersona` cloning requests.
- **4-tier hardware profile + on-demand installer**: detects CPU/RAM/GPU/VRAM/SIMD into VoxForge's four tiers, shows compatible engines and licenses, and installs optional weights only on explicit user action with SHA-256 verification, progress, and cancellation. Nothing is downloaded automatically.
- **Real-time mobile & desktop PWA**: binary WebSocket PCM16 streaming (`AudioWorklet` + pre-roll buffer), sustained-speech echo-safe barge-in, full-screen reactive Voice Orb overlay, day-grouped threads, markdown + code copy, and expandable web source citations.
- **Optional vision image input & capability-gated live screen share (V3 Slices 1–2)**: attach up to 4 images per turn via file picker, camera capture, or paste. For live screen sharing (desktop/tab) or live camera frames in Voice Call, controls activate **only** when the resolved active model has verified `supports_vision === true` (unknown/non-vision models are blocked). Live frames stay strictly in session RAM (30 s TTL, never saved to SQLite unless you click **Pin**), never go to STT/TTS/Edge/remote speech, and auto-stop if you switch to a non-vision model. Includes a 1-click **Test vision** probe in Settings → Models and latest-turn image history windowing to keep token costs flat. See [SPEC-V3.md](SPEC-V3.md).
- **Per-conversation persona prompts, export & latency waterfall**: pair custom persona instructions with any imported `.voxpersona` voice, export chats as Markdown or JSON (raw image blobs excluded by default), add common providers with 1-click presets (`Ollama`, `LM Studio`, `vLLM`, `OpenRouter`, `Anthropic`), and inspect turn timing (`STT → Search → LLM TTFT → TTS TTFA`) plus cumulative estimated `$0.00/min` speech savings in Settings → Diagnostics.

---

## Architecture

![VoxPilot Architecture](docs/architecture.svg)

## Screenshots

| Live Screen Share (Capability-Gated) | Reactive Voice Orb |
|---|---|
| ![Live Screen Share](docs/screenshots/desktop-screen-share.png) | ![Voice Orb](docs/screenshots/voice-orb.png) |

| Provider Presets & Vision Probe | Latency Waterfall & `$0/min` Savings |
|---|---|
| ![Models & Presets](docs/screenshots/models-presets.png) | ![Diagnostics](docs/screenshots/diagnostics.png) |

<p align="center">
  <img src="docs/screenshots/mobile.png" alt="VoxPilot Mobile PWA" width="260" />
</p>

```text
Phone / Desktop Browser PWA (React 19 + Redux Toolkit + RTK Query + AudioWorklet)
   │  HTTPS + Binary/JSON WebSocket (/ws)
   ▼
VoxPilot Self-Hosted Backend (FastAPI + SQLite WAL)
   ├── Silero VAD + Pre-roll Ring Buffer + Barge-in Gate
   ├── STT Registry (Faster-Whisper local default + opt-in remote rescue)
   ├── Language Resolver (script detection + BCP-47 directive)
   ├── LLM Registry & Orchestrator (OpenAI-compatible / Anthropic + tool loop + SearXNG)
   ├── Spoken-Text Normalizer (Markdown/URLs/Code -> Natural Speech)
   ├── TTS Capability Registry & Language-Aware Router
   │      ├── Local clone engines (.voxpersona) + local presets
   │      ├── Edge TTS presets (opt-in, presets only, never cloning)
   │      └── OpenAI-compatible TTS (opt-in, presets/fallback only)
   └── Engine Catalog + On-Demand Weight Installer (SHA-256, cancellable)
```

---

## Cloned Voice Workflow (VoxForge → VoxPilot)

1. Install and open **VoxForge** when you want to create, blend, or refine a voice.
2. Export the voice profile as a portable `.voxpersona` file (`GET /v1/voices/{id}/export` or Studio UI).
3. Open **VoxPilot → Voice Library** and drop the `.voxpersona` file. Both the canonical nested `PersonaBundle` envelope and the legacy flat shape are accepted; path-only bundles and unsupported `format_version` values are rejected.
4. VoxPilot extracts and normalizes the reference audio (`data/voices/<id>/ref.wav`), preserves metadata and additional reference samples, and shows whether the voice is `Clone ready` or `Fallback only` based on installed clone engines and language support.
5. You can keep using VoxForge or close it — VoxPilot speaks the imported voice without VoxForge running.

### Multilingual routing and the Edge TTS clone boundary

- Language resolution order: explicit language directive → STT language (voice turns, probability ≥ 0.5) → detected script (typed non-Latin text) → conversation `last_language` → default language. Latin script alone resolves as `und`.
- Clone routing prefers compatible local clone engines (for example IndicF5/OmniVoice for `ml-IN`, Chatterbox Multilingual/OmniVoice for `hi-IN`/`ar-SA`, Qwen3-TTS on supported Tier 3+ languages, Chatterbox-Nano on CPU English). Qwen3-TTS is never selected for Malayalam, Hindi, or Arabic.
- When no compatible clone engine is installed or available, the router falls back to a matching local preset (for example Piper `ml_IN-arjun-medium` for Malayalam), then Edge TTS if enabled, then remote TTS if configured. Each fallback emits a `voice_route` event before audio with `mode: "fallback"`, the reason, and a user-visible notice/badge.
- **Edge TTS cannot clone.** It is an optional preset provider with a bundled catalog of 312 voices across 142 locales. It is disabled by default; enabling it requires an explicit consent toggle, and the UI states that it uses preset neural voices over the network, cannot clone voices, and sends text off the host. `.voxpersona` reference audio is never passed to Edge TTS or any preset/remote TTS endpoint.
- Set `VOICE_FALLBACK_MODE=strict` (or choose Strict in Settings) to refuse substitution and return `VOICE_FALLBACK_BLOCKED` when no compatible clone engine exists.
- Remote STT rescue is also off by default. When enabled, only uncertain, empty, or unavailable local transcripts above the minimum audio duration are sent to the configured OpenAI-compatible `/audio/transcriptions` endpoint; confident local transcripts stay local. Rescue failures keep the local transcript when available and emit a notice.

---

## Hardware Tiers

VoxPilot mirrors VoxForge's four hardware tiers using real probes only (no fabricated GPUs):

| Tier | Host criteria | Recommended presets | Recommended cloning |
|---|---|---|---|
| Tier 1 Minimal | below Standard (no AVX2/NEON and under 6 GB RAM, no GPU) | Piper (incl. Malayalam `ml_IN-arjun-medium`) | none recommended (optional Edge/remote TTS) |
| Tier 2 Standard | AVX2/NEON or 6 GB+ RAM, below Pro | Piper, Kokoro, Pocket TTS presets | Pocket TTS (gated), Chatterbox-Nano (English CPU) |
| Tier 3 Pro | 4 GB+ VRAM or 12 GB+ RAM | Piper, Kokoro, Pocket TTS | Qwen3-TTS 0.6B Base (10 languages), IndicF5 (11 Indic languages, gated), Chatterbox Multilingual (23 languages, archived), Chatterbox Turbo (English low latency) |
| Tier 4 Enterprise | 8 GB+ VRAM and 16 GB+ RAM | Piper, Kokoro, Pocket TTS | Tier 3 engines + Qwen3-TTS 1.7B Base + OmniVoice (600+ languages, restricted CC-BY-NC opt-in) |

Tier 3 deliberately keeps STT on CPU `int8` so cloned TTS fits in VRAM; Tier 4 uses `large-v3-turbo` on CUDA. Tier defaults can be overridden with `STT_ENGINE`, `STT_MODEL`, `STT_DEVICE`, and `TTS_ENGINE`.

### Engine catalog and installer

Settings → Engines lists each catalog engine with runtime status (`ready`, `missing_package`, `weights_missing`, `not_supported`, `remote_disabled`), supported languages, minimum tier/VRAM, license, and download size. Installing weights is always user-triggered: the backend validates hardware, disk space, catalog allowlist (HTTPS + SHA-256), and any restricted-license acknowledgment, then streams downloads with progress and cancellation. The installer manages weights only — it never runs `pip` or shell commands. Missing Python packages show the matching `pip install -e ".[extra]"` hint. Startup, voice import, and chat never trigger downloads.

Optional engines with gated weights (IndicF5, Pocket TTS cloning) return manual instructions. OmniVoice weights are restricted (CC-BY-NC) and require explicit acknowledgment before install.

---

## Quick Start

### 1. Native Run (Windows / macOS / Linux — No Docker Needed)

Copy `.env.example` to `backend/.env` for native runs (the backend resolves `.env` relative to its working directory) or to the repo root for Docker, set your text LLM (`Ollama` or API key), then run:

```powershell
# Windows
.\run.ps1
```

```bash
# macOS / Linux
chmod +x run.sh && ./run.sh
```

Open `http://localhost:5173`.

Install optional Python extras inside `backend/.venv` only when you need those engines:

```bash
# Fast CPU/ONNX STT + preset TTS (Kokoro / Piper) + Silero VAD
pip install -e "backend[speech]"

# Optional zero-shot cloning engines (.voxpersona runtime)
pip install -e "backend[cloning]"

# Optional Edge TTS preset provider + audio decoding
pip install -e "backend[edge]"
```

### 2. Docker Compose (Production Server + SearXNG + HTTPS for Phones)

Mobile browsers require **HTTPS** for microphone access (`getUserMedia`) outside `localhost`.

```bash
cp .env.example .env
# Edit .env: set LLM credentials and VOXPILOT_ACCESS_TOKEN for phone security
docker compose up -d --build
```

For phones on Tailscale, expose HTTPS via `tailscale serve https / http://127.0.0.1:8000` or point `deploy/Caddyfile` to your domain.

### 3. First run in the UI

1. Open **Settings → Models**: the V1 `LLM_*` env values seed an `env-default` provider on first V2 start. Add or edit providers, test connections, discover/manually add models, optionally set pricing and the `Image / vision input` capability, and choose the global default.
2. Use the top-bar model picker to override the model for one conversation; the selection persists per conversation across reloads.
3. Import a `.voxpersona` bundle from **Voice Library**, choose a voice, and use the language pill (`Auto` or a BCP-47 tag such as `ml-IN`) when you want an explicit target language.
4. Open **Settings → Speech & Language** to configure fallback mode, preferred TTS engine, Edge TTS consent, remote STT + rescue, and remote TTS. Remote speech settings stay off until you enable them.
5. Open **Settings → Engines** to inspect the detected hardware tier and install optional weights on demand.

---

## Runtime settings and environment

Runtime settings live in SQLite `app_settings` and are seeded from environment variables on first start; after that, SQLite/UI settings win. Supported V2 env seeds:

- `VOXPILOT_SECRET_KEY`: Fernet key (URL-safe base64 32-byte key) for the secret vault. Empty generates `<data_dir>/.voxpilot.key` with owner-only permissions where supported.
- `VOXPILOT_LANGUAGE_DIRECTIVE`: `auto` or a BCP-47 tag.
- `VOICE_FALLBACK_MODE`: `language_fallback` (default) or `strict`.
- `EDGE_TTS_ENABLED`: `false` by default. Enabling through env counts as explicit opt-in; the UI still shows the disclosure.
- Remote STT rescue and remote TTS are configured in Settings → Speech & Language and stored in SQLite; their API keys are encrypted in the `secrets` table and exposed only as write-only inputs / `has_api_key` flags.

Access control: empty `VOXPILOT_ACCESS_TOKEN` leaves the API open (loopback/dev). Set a token for remote or phone access; REST requires `Authorization: Bearer <token>` or `x-access-token`, the WebSocket appends `?token=`, and `/api/system/health` stays open.

### Migration from V1

- **Database**: an idempotent `PRAGMA user_version` migration (`1 → 2`) runs in place on first V2 start. V1 conversations, messages, and imported voices are preserved; new columns default to `language_directive='auto'`, `last_language=''`, and `voice_route_json='{}'`. Back up `voxpilot.db` before upgrading production data as usual.
- **Config**: existing `LLM_*`, `STT_*`, `TTS_ENGINE`, `DEFAULT_VOICE_ID`, `VOXPILOT_ACCESS_TOKEN`, and `VOXPILOT_DATA_DIR` keep working. `LLM_*` values seed the `env-default` provider only while the provider registry is empty; later changes should be made in Settings → Models (or by updating the seeded provider).
- **Hardware tiers**: V1 tier IDs were replaced by V2's `tier_1_minimal`, `tier_2_standard`, `tier_3_pro`, and `tier_4_enterprise`; frontend types and tests were updated together.
- **API/WebSocket**: existing endpoints and frames remain backward compatible; V2 fields/events are additive apart from the tier enum.
- **`.voxpersona`**: canonical VoxForge bundles and legacy flat profiles remain supported.
- **V3 Slice 1 (vision)**: `PRAGMA user_version` migrates `2 → 3`, adding `messages.attachments_json TEXT NOT NULL DEFAULT '[]'` and nullable `llm_models.supports_vision`. Existing messages default to no attachments and existing models default to unknown vision capability. Image inputs are optional, local-first, and only sent to the active LLM provider/model. See [SPEC-V3.md](SPEC-V3.md).

---

## Third-party licenses and optional extras

VoxPilot itself is licensed under `AGPL-3.0-only`. Optional engines, Python packages, and model weights carry their own licenses; the engine catalog displays each engine's license in Settings → Engines before installation. Notable boundaries:

- `cryptography` (Apache-2.0 / BSD) is required for the encrypted secret vault; its bundled OpenSSL is used for Fernet encryption.
- `edge-tts` and `soundfile` (optional `[edge]` extra) enable the opt-in Edge TTS preset adapter and MP3/WAV decoding. `soundfile` is BSD-3-Clause and bundles libsndfile (LGPL-2.1); `edge-tts` is `LGPL-3.0-only AND MIT`. Review those terms before redistributing a bundled build.
- `[speech]` installs Faster-Whisper/CT2, ONNX Runtime, Kokoro-ONNX, and Piper; `[cloning]` installs optional cloning runtimes (Pocket TTS, Chatterbox, Qwen3-TTS, soundfile). Each project ships under its own license.
- Model weights downloaded by the installer are governed by their upstream licenses. OmniVoice weights are CC-BY-NC and require explicit acknowledgment; IndicF5 and Pocket TTS cloning weights are gated upstream. VoxPilot does not redistribute weights.
- Piper voices carry their own MIT/model-card terms, and the Piper runtime is GPL-3.0-or-later.

Review the licenses of any optional engine or weight before deploying VoxPilot as a network service.

---

## Verification Commands

```powershell
# Backend tests, lint, strict typecheck (run from backend/)
cd backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app

# Frontend typecheck, lint, tests, build (run from frontend/)
cd ..\frontend
npm run typecheck
npm run lint
npm test
npm run build
```

---

## FAQ

**Does VoxPilot require VoxForge to stay running?**
No. Clone or blend a voice once in VoxForge, export its `.voxpersona` bundle, and import it into VoxPilot. VoxPilot runs standalone with zero runtime dependency on VoxForge.

**How much does voice chat cost per minute?**
Speech-to-text (`Faster-Whisper`), voice activity detection (`Silero VAD`), and local text-to-speech (`Piper`, `Kokoro`, `Pocket TTS`, `Chatterbox`, `Qwen3-TTS`, `IndicF5`, `OmniVoice`) run on your own hardware at **$0.00/min API fee**. You pay only for electricity/hosting and optional external text-LLM tokens (or run `Ollama` free locally).

**Can it see my screen or camera on every model?**
No. Static image attachments reject models marked `supports_vision = false`. Live screen sharing and live Voice Call camera streaming are **strictly gated** and only activate when the resolved active model has verified `supports_vision = true` (use the 1-click **Test vision** probe in Settings → Models). Live frames live only in session RAM (30 s TTL) and are never saved unless pinned.

**Does microphone capture work on phones?**
Yes, as a mobile PWA over **HTTPS**. Browsers block `getUserMedia` on plain HTTP outside `localhost` — use `docker-compose.yml` with Caddy HTTPS or `tailscale serve https / http://127.0.0.1:8000`.

**Do any voice/LLM API keys leak to the browser?**
No. Keys are stored encrypted in SQLite via Fernet (`VOXPILOT_SECRET_KEY` or `<data_dir>/.voxpilot.key`), exposed only as write-only inputs and `has_api_key` flags, and never bundled into the frontend build. See [SECURITY.md](SECURITY.md).

---

## License

Licensed under the **GNU Affero General Public License v3.0 only** (`AGPL-3.0-only`). See [LICENSE](LICENSE).

If you run a modified version of VoxPilot as a network service, AGPL-3.0 requires you to make the corresponding source code available to its users.

## Roadmap

- V1: self-hosted real-time voice/chat PWA with standalone `.voxpersona` import, local speech engines, and web search.
- V2: provider-agnostic LLM registry + picker, language pipeline, multilingual TTS/STT routing with visible fallback, optional Edge TTS and OpenAI-compatible speech endpoints, 4-tier hardware profile, on-demand weight installer, and V2 docs/verification. See [SPEC-V2.md](SPEC-V2.md) and [tasks/todo-v2.md](tasks/todo-v2.md).
- V3 (current, Slices 1–2): optional vision image input, 1-click vision probe, strictly capability-gated live screen share & Voice Call live camera (RAM-only ephemeral frames + Pin snapshot), image history windowing, rolling memory compaction, per-conversation persona prompts, Markdown/JSON export, provider quick-add presets, visual latency waterfall + `$0.00/min` speech savings ledger, CI workflow, and architecture diagram. See [SPEC-V3.md](SPEC-V3.md) and [tasks/todo-v3.md](tasks/todo-v3.md).
- Beyond V3 Slice 2: native mobile wrapper, wake-word detection, multi-tenant auth, distributed GPU workers, UI-loaded third-party engine plugins, and message editing/branching trees. See [SPEC-V3.md](SPEC-V3.md).
