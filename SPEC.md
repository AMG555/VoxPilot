# Spec: VoxPilot — Self-Hosted Real-Time Voice & Chat AI Agent (V1)

> V1 is the shipped baseline. [SPEC-V2.md](SPEC-V2.md) documents the shipped provider-agnostic, multilingual V2 runtime.

## 1. Objective

VoxPilot is a self-hosted, privacy-first conversational AI platform for desktop browsers and mobile phones (PWA). It pairs a high-precision, low-latency real-time voice call interface and rich markdown chat workspace with:

- **Standalone Cloned Voice Import (`.voxpersona`)**: Users create or export a `.voxpersona` bundle once (e.g. from VoxForge) and import it directly into VoxPilot. Once imported, VoxPilot runs speech synthesis completely standalone with **zero runtime dependency** on VoxForge.
- **Best-in-Class Open-Weight STT & TTS**: Hardware-tiered local speech models (`Silero VAD`, `Faster-Whisper`, `whisper.cpp`, `Chatterbox-Turbo`, `Qwen3-TTS`, `OmniVoice`, `Kokoro-82M`, `Piper`) with automatic CPU/GPU placement so constrained 4 GB VRAM systems and multi-GPU servers both run smoothly without OOM.
- **Tool-Calling Agent Orchestration & Web Search**: Streaming LLM loop supporting live `web_search` and `fetch_page` tool execution, inline clickable source citations in chat, and simultaneous dual-channel output (full markdown in UI, cleaned natural prose for speech).
- **Mobile & Web Native Ergonomics**: Installable PWA with `AudioWorklet` capture/playback, binary WebSocket audio transport, hardware echo cancellation, wake lock, reactive Voice Orb overlay, instant barge-in interruption, and server-side SQLite persistence across devices.

### Success Criteria (Testable V1 Targets)
1. **Standalone `.voxpersona` Lifecycle**: Uploading a valid `.voxpersona` JSON file via `POST /api/voices/import` extracts reference WAV + transcript + metadata, survives server restart, previews via `GET /api/voices/{id}/preview`, and synthesizes replies with zero external speech server running.
2. **Low-Latency Voice Turn & Barge-In**:
   - First spoken audio frame reaches client in `< 900 ms` after VAD speech-end on GPU tier (or `< 1500 ms` on CPU preset tier).
   - Barge-in cuts client speaker output locally in `< 50 ms` and cancels active server LLM + TTS tasks cleanly without stale audio leaking into the next turn.
   - Pre-roll buffer (`>= 300 ms`) prevents clipped opening consonants.
3. **Web Search Grounding**: Asking a current-events question triggers `web_search` tool execution, displays live searching indicator + structured source cards in chat, and speaks a natural citation-free summary.
4. **Phone & Desktop Browser Compatibility**: Works over HTTPS on iOS Safari and Android Chrome (mic capture, audio unlock on gesture, wake lock, responsive sidebar + full-screen Voice Mode), plus works locally without Docker on Windows/Linux/macOS (`uvicorn` + `vite`).
5. **100% Clean-Room Identity**: Zero references to any third-party proprietary assistant product or brand anywhere in code, comments, UI copy, configs, or documentation.

---

## 2. Architecture Overview

```text
+-------------------------------------------------------------------+
|               Web & Mobile PWA (React 19 + RTK + TS)              |
|  - Chat Workspace (Markdown, Citations, Composer, Day Sidebar)    |
|  - Full-Screen Voice Call Mode (Reactive Orb, Captions, Controls) |
|  - AudioWorklet Capture (16kHz PCM16 + Pre-roll) & Stream Player  |
+---------------------------------+---------------------------------+
                                  | HTTPS REST + WSS (Binary Audio + JSON Control)
                                  v
+-------------------------------------------------------------------+
|                   VoxPilot Backend (FastAPI)                      |
|                                                                   |
|  [realtime-gateway]  REST API + WebSocket Turn Coordinator        |
|         |                                                         |
|         +---> [audio-vad]       Silero VAD + Barge-in State       |
|         +---> [speech-stt]      Faster-Whisper / whisper.cpp      |
|         +---> [orchestrator]    Streaming LLM + Tool Loop         |
|         |        +---> [web-search]  SearXNG / Brave / Page Read  |
|         |        +---> Spoken-Text Normalizer + SQLite Store      |
|         +---> [speech-tts]      Zero-Shot (.voxpersona) + Presets |
|                  +---> [voice-profiles]  .voxpersona Importer     |
+-------------------------------------------------------------------+
```

### Host Tier Placement & Zero-Cost Speech Economics
Speech (VAD + STT + Cloned TTS) runs 100% locally at **$0/min**; users pay (or run local `Ollama`) only for **text LLM tokens** — avoiding expensive multimodal audio API rates.

VoxPilot probes CPU threads, RAM, and CUDA/MPS VRAM at startup (`HardwareProfile`) and assigns component placement to avoid VRAM contention (critical on 4 GB VRAM GPUs):

| Host Tier | Hardware | Default STT Placement | Default TTS (`.voxpersona` / Preset) |
|---|---|---|---|
| **Tier 1 (CPU Only / $5 VPS)** | 2–4 CPU Cores, >= 4 GB RAM | `faster-whisper` (`small`/`base`, `int8`, CPU) or `whisper.cpp` | Clone: `pocket-tts` (~100M, CPU ~150 ms, zero-shot); Preset: `kokoro-82m` / `piper` (CPU) |
| **Tier 2 (Entry GPU — 4 GB VRAM)** | CUDA 4 GB (e.g. GTX 1650) | `faster-whisper` (`small` or `distil-large-v3`, `int8`, **CPU** to preserve VRAM for cloned TTS, or `cuda` with `pocket-tts`/`kokoro`) | Clone: `chatterbox-turbo` (`fp16`, CUDA) or `pocket-tts` (CPU) / `qwen3-tts` (`0.6B`); Preset: `kokoro-82m` |
| **Tier 3 (Pro GPU — >= 8 GB VRAM)** | CUDA >= 8 GB / Apple MPS >= 16 GB | `faster-whisper` (`large-v3-turbo`, `float16`, CUDA) | Clone: `chatterbox-turbo` / `qwen3-tts` / `omnivoice` (CUDA); Preset: `kokoro-82m` |

---

## 3. Module Boundaries & Key Contracts

### 3.1 `voice-profiles` (`.voxpersona` Standalone Importer)
- Accepts both the canonical VoxForge `PersonaBundle` envelope (`format_version: 1`, nested `profile`, `prosody_defaults`, optional `avatar_base64` / `additional_reference_audio_base64`) and the legacy flat profile shape:
  - Required fields: `name`, inline `reference_audio_base64` (non-empty valid WAV/PCM/FLAC/MP3 audio <= 25 MB decoded, encoded as base64, URL-safe base64, data URI, or VoxForge legacy hex). Path-only bundles (`reference_audio_path` without inline audio) are rejected. Unsupported `format_version` values are rejected.
  - Optional preserved fields: `id` (or generated slug), `engine_id`, `description`, `language` (default `"en-US"`), `gender`, `reference_transcript`, `embedding` (`float[]`), `clone_capabilities`, `similarity_score`, `sample_count`, `version`, `metadata`, `created_at`, `refined_at`; envelope fields `prosody_defaults`, `avatar_base64`, and up to 8 additional inline reference samples are preserved in profile metadata (`voxpersona_*` keys) and `ref_extra_<n>.wav` files.
- On import:
  1. Validates schema with Pydantic v2; rejects malformed audio, path-only bundles, unsupported format versions, or oversized payloads (`422`, with large request fields omitted from error details).
  2. Normalizes reference audio to mono 24 kHz WAV (`data/voices/<profile_id>/ref.wav`) with peak normalization and silence trimming, storing original transcript and metadata in SQLite `voice_profiles` table.
  3. **Pre-computes speaker conditioning cache** (`speaker_cache_<engine>.pt` / `.safetensors`) when active TTS engine supports state caching, eliminating reference audio re-encoding per turn.
  4. Never calls external VoxForge APIs at runtime.
  5. Voice creation/cloning stays strictly in VoxForge; VoxPilot only imports `.voxpersona` bundles (plus built-in presets) and speaks them locally.
- Endpoints:
  - `GET /api/voices` — lists built-in preset voices + imported `.voxpersona` profiles + engine compatibility status.
  - `POST /api/voices/import` — imports `.voxpersona` JSON file (`multipart/form-data` or `application/json`).
  - `DELETE /api/voices/{id}` — deletes an imported profile and its audio directory (protects built-in presets).
  - `GET /api/voices/{id}/preview` — synthesizes (and LRU-caches) a short sample clip in the profile's language.
  - `POST /api/tts` — synthesizes arbitrary text (up to 4000 characters) with any selected preset or imported clone voice and returns mono 16-bit PCM WAV plus route headers (`X-VoxPilot-Engine`, `X-VoxPilot-Voice-Mode`, `X-VoxPilot-Language`, `X-VoxPilot-Uses-Network`, `X-VoxPilot-Fallback-Reason`). Uses the same clone/fallback rules as chat; never silently substitutes a clone.

### 3.2 `audio-vad` & `speech-stt`
- **Client Capture**: `AudioWorklet` captures mono 16 kHz float32/PCM16 frames (`32 ms` / `512` samples per frame) with browser `echoCancellation: true`, `noiseSuppression: true`, `autoGainControl: true`.
- **Binary WebSocket Audio Frames**: Client streams raw binary PCM16 frames (`[0x01][seq:u32][pcm_bytes]`) while mic is live — eliminating 33% base64 + JSON parsing overhead.
- **Server Silero VAD**:
  - Maintains a `400 ms` pre-roll ring buffer so initial syllables are never clipped.
  - Triggers `speech_start` after `3` consecutive voiced frames (`~96 ms`).
  - While assistant is speaking (`assistant_speaking=True`), requires stricter sustained speech (`>= 6` frames / `~192 ms` above higher probability threshold `0.75`) to trigger **barge-in** (`interrupt`), preventing speaker echo bleed.
  - Triggers `speech_end` after configurable silence tail (`320 ms` default via `VAD_SILENCE_MS`), immediately flushing utterance buffer into STT.
- **STT Decoding**:
  - Decodes directly from in-memory `io.BytesIO` WAV/PCM buffer (no temp disk file).
  - Returns `Transcript(text, language, language_probability, avg_logprob, no_speech_prob, duration_s)`.
  - Low-confidence / noise gate filters coughs and silence without burning an LLM call.

### 3.3 `speech-tts`
- Unified async `TTSEngine` protocol (`synthesize_stream(text, voice_profile, rate, cancel_event) -> AsyncIterator[AudioFrame]`).
- **Engines**:
  - `pocket-tts`: lightweight ~100M CPU-fast zero-shot `.voxpersona` engine (~150 ms latency, runs on 2+ CPU cores without GPU; note Hugging Face cloning weights require user HF token acceptance, whereas `kokoro`/`piper` need no HF auth).
  - `chatterbox-turbo`: primary GPU zero-shot `.voxpersona` engine (350M, ~150–200 ms TTFB, supports expressive tags `[laugh]`, `[sigh]`, MIT).
  - `qwen3-tts` / `omnivoice`: zero-shot `.voxpersona` multilingual cloning (`ref.wav` + `reference_transcript`).
  - `kokoro`: fast CPU/GPU preset engine (`82M`, Apache-2.0, zero gated auth).
  - `piper`: ultra-lightweight CPU fallback (`ONNX`).
- **Pre-Encoded Speaker Cache**: Caches conditioned speaker prompt/latents per `(profile_id, engine)` so every live reply skips re-encoding reference WAV.
- **Engine Auto-Routing**: If user selects an imported `.voxpersona` profile, VoxPilot selects the best installed zero-shot cloning backend compatible with target language and host hardware; if chosen engine is missing weights or fails, logs error and degrades visibly with a client notice rather than failing silently.
- **Streaming Chunk Strategy**:
  - First clause released quickly (`10–50` chars at `, ; : . ! ?`) for low time-to-first-audio.
  - Subsequent chunks aligned to sentence boundaries (`45–240` chars).
  - Emits binary WebSocket audio frames (`[0x02][turn_id:u32][sample_rate:u32][pcm16_bytes]`).

### 3.4 `orchestrator` & `web-search`
- **Multi-Provider LLM Client**:
  - Supports any standard `/v1/chat/completions` endpoint (Ollama, vLLM, OpenRouter, cloud endpoints) and Anthropic `/v1/messages` SSE format, configured via `.env` or Settings API (secrets stay server-side only).
- **Agentic Tool Loop (max 4 tool rounds per turn)**:
  - `web_search(query: str, max_results: int = 5)`: queries self-hosted `SearXNG` JSON API (`/search?format=json`) or optional `Brave` / `Tavily` adapter.
  - `fetch_page(url: str)`: SSRF-validated HTTP fetch (blocks loopback, link-local, RFC1918 private ranges, metadata IPs) + clean readability text extraction (capped to `8000` chars).
  - Emits real-time status events to UI (`thinking`, `searching` with query, `reading_sources`).
- **Dual-Channel Output**:
  - **UI Channel (`assistant_delta` / `assistant_done`)**: full rich markdown, code blocks, lists, and structured `citations: [{title, url, domain, snippet}]`.
  - **Voice Channel (`SpokenTextNormalizer`)**: strips markdown syntax (`**`, `#`, backticks), omits fenced code blocks (speaking `"I put the code in the chat"`), replaces raw URLs with domain or source name, and expands common symbols so speech sounds natural.
- **Persistence & Memory**:
  - Server-side SQLite (`aiosqlite` + WAL mode) storing `conversations`, `messages`, `citations`, `voice_profiles`, and `app_settings`.
  - Background rolling summary compaction keeps prompt context bounded without losing long-term facts.

### 3.5 `realtime-gateway` (WebSocket Protocol)
- **Client -> Server**:
  - Binary `[0x01][seq:u32][pcm16_16k_mono]` — live mic audio frames.
  - JSON `{"type": "start_session", "conversation_id": "..."}` — attach/resume thread.
  - JSON `{"type": "text_turn", "text": "...", "web_search": true, "speak": true}` — typed prompt.
  - JSON `{"type": "interrupt"}` — user barge-in / manual stop.
  - JSON `{"type": "set_config", "voice_id": "...", "rate": 1.0, "web_search": true, "voice_mode": true}`.
  - JSON `{"type": "ping"}`.
- **Server -> Client**:
  - Binary `[0x02][turn_id:u32][sample_rate:u32][pcm16_mono]` — synthesized TTS audio stream.
  - JSON `{"type": "status", "state": "idle|listening|transcribing|thinking|searching|speaking", "detail": "..."}`.
  - JSON `{"type": "transcript", "role": "user", "text": "...", "language": "en", "turn_id": 1}`.
  - JSON `{"type": "tool_event", "tool": "web_search", "query": "...", "status": "running|done", "results": [...]}`.
  - JSON `{"type": "assistant_delta", "turn_id": 1, "delta": "..."}`.
  - JSON `{"type": "assistant_done", "turn_id": 1, "text": "...", "citations": [...]}`.
  - JSON `{"type": "audio_complete", "turn_id": 1}` / `{"type": "interrupted", "turn_id": 1}`.
  - JSON `{"type": "metrics", "turn_id": 1, "ms": {"stt": 0, "search": 0, "llm_first_token": 0, "tts_first_audio": 0}, "usage": {"prompt_tokens": 0, "completion_tokens": 0, "speech_cost_usd": 0.0}}`.
  - JSON `{"type": "error", "code": "...", "message": "..."}`.

### 3.6 `web-pwa` (Frontend UI/UX)
- **Framework & State Management**:
  - React 19 + TypeScript (strict) + Vite + `vite-plugin-pwa`.
  - **Redux Toolkit (`@reduxjs/toolkit`) + `RTK Query`** for all client state (`conversations`, `activeTurn`, `voiceCall`, `settings`, `ui`) and REST API caching/invalidation (`/api/conversations`, `/api/voices`, `/api/system/hardware`).
- **Visual Design & Screens**:
  1. **Chat Workspace**:
     - Left collapsible sidebar (drawer on mobile) with `New chat`, day-grouped conversation list (`Today`, `Yesterday`, `Previous 7 Days`), delete/rename actions.
     - Top bar with active voice/model pill, Voice Call shortcut, and Settings button.
     - Centered readable chat column (`max-w-3xl`), streaming markdown renderer with syntax-highlighted code blocks + copy button, inline `"Searching the web..."` shimmer indicator, and clickable source pill/drawer.
     - Floating pill composer at bottom: multiline auto-grow textarea, Web Search toggle chip, Voice Dictate mic button, Enter-to-send, and dedicated **Voice Mode** launch icon button.
  2. **Full-Screen Voice Mode Overlay**:
     - Edge-to-edge calm atmospheric dark/light canvas centered on a reactive **Fluid Voice Orb** animated smoothly via Web Audio RMS + frequency bands (distinct motion signatures for `Listening`, `Thinking`, `Searching`, `Speaking`).
     - Live toggleable captions bar, Mute/Unmute mic button, End Call (`X`) button.
     - Instant user barge-in stops `AudioContext` scheduled buffer nodes immediately (`< 50 ms`) and sends `interrupt`.
  3. **Voice Library & Settings Sheet**:
     - Drag-and-drop **Import `.voxpersona`** dropzone with validation feedback, language badge, and `Preview` play button.
     - Voice selector grouping `Cloned Voices` (`.voxpersona`) and `Built-in Voices` (`Kokoro` / `Piper`).
     - Speech speed (`0.75x–1.5x`), Web Search default toggle, LLM/Hardware status diagnostics.
  4. **Mobile Phone Polish**:
     - `100dvh` viewport sizing, safe-area inset padding (`env(safe-area-inset-bottom)`), `AudioContext` gesture unlock on first mic/call tap, `navigator.wakeLock` during active voice call, offline banner, PWA manifest + icons.

---

## 4. Tech Stack & Project Structure

### Tech Stack
- **Backend**: Python `3.11+` (`3.13` compatible), `FastAPI`, `uvicorn[standard]`, `pydantic>=2.9`, `pydantic-settings`, `aiosqlite`, `httpx`, `numpy`, `faster-whisper`, `onnxruntime` (Silero VAD), `kokoro-onnx` / `piper-tts` / optional `chatterbox-tts` & `qwen-tts`, `trafilatura` (page reader).
- **Search**: Self-hosted `SearXNG` (`docker-compose.yml`) or configurable HTTP search provider (`SEARXNG_URL` / `BRAVE_API_KEY` / `TAVILY_API_KEY`).
- **Frontend**: `React 19`, `TypeScript 5.x`, `@reduxjs/toolkit`, `react-redux`, `lucide-react`, `react-markdown`, `remark-gfm`, `tailwindcss`, `vite`, `vite-plugin-pwa`.

### Directory Layout
```text
VoxPilot/
├── SPEC.md
├── spec/
│   └── capability-map.md
├── docker-compose.yml              # Optional full stack (backend + frontend + SearXNG + Caddy HTTPS)
├── .env.example
├── backend/
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py                 # FastAPI app, lifespan, static PWA hosting
│   │   ├── config.py               # Pydantic settings + hardware tier probe
│   │   ├── db/
│   │   │   ├── database.py         # aiosqlite schema & connection pool
│   │   │   └── repositories.py     # Conversation, message, voice profile repos
│   │   ├── models/
│   │   │   ├── voice.py            # .voxpersona & VoiceProfile Pydantic schemas
│   │   │   ├── chat.py             # Conversation, Message, Citation schemas
│   │   │   └── ws.py               # WebSocket frame & event contracts
│   │   ├── routers/
│   │   │   ├── conversations.py    # CRUD conversations & messages
│   │   │   ├── voices.py           # List, import .voxpersona, preview, delete
│   │   │   ├── system.py           # Health, hardware tier, runtime settings
│   │   │   └── ws.py               # Binary/JSON real-time voice/chat socket
│   │   └── services/
│   │       ├── hardware.py         # CPU/RAM/CUDA/MPS probe & placement planner
│   │       ├── vad.py              # Silero VAD + pre-roll ring buffer
│   │       ├── stt.py              # Open-weight STT registry
│   │       ├── tts/
│   │       │   ├── base.py         # TTSEngine protocol + sentence chunker
│   │       │   ├── chatterbox.py   # Zero-shot .voxpersona engine
│   │       │   ├── qwen3.py        # Multilingual zero-shot .voxpersona engine
│   │       │   ├── kokoro.py       # Fast preset engine
│   │       │   └── piper.py        # Lightweight CPU fallback
│   │       ├── search.py           # SearXNG / Brave / Tavily + SSRF-safe reader
│   │       ├── text_normalizer.py  # Markdown -> natural spoken text
│   │       └── orchestrator.py     # Streaming LLM + tool loop + memory compaction
│   └── tests/
│       ├── test_voxpersona_import.py
│       ├── test_text_normalizer.py
│       ├── test_search_ssrf.py
│       ├── test_orchestrator_tools.py
│       ├── test_vad_barge_in.py
│       └── test_ws_protocol.py
└── frontend/
    ├── package.json
    ├── tsconfig.json
    ├── vite.config.ts
    └── src/
        ├── app/
        │   ├── store.ts            # Redux store configuration
        │   └── api.ts              # RTK Query API slice
        ├── features/
        │   ├── chat/               # chatSlice, ChatView, MessageBubble, CitationDrawer, Composer
        │   ├── voiceCall/          # voiceCallSlice, VoiceOrbOverlay, FluidOrbCanvas
        │   ├── voices/             # voicesSlice, VoiceLibraryModal, VoxPersonaDropzone
        │   └── sidebar/            # DayGroupedSidebar
        ├── audio/
        │   ├── worklets/
        │   │   └── pcm-capture.worklet.ts
        │   ├── captureManager.ts   # Mic stream, AudioWorklet, resample 16kHz PCM16
        │   ├── playbackManager.ts  # Scheduled AudioBuffer queue + instant barge stop
        │   └── wsClient.ts         # Binary + JSON WebSocket client
        ├── hooks/
        │   └── useWakeLock.ts
        └── tests/
```

---

## 5. Commands

```powershell
# Backend setup & run (native Windows/Linux/macOS without Docker)
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Backend tests & typecheck
pytest -v
ruff check app tests
mypy app

# Frontend setup & run
cd frontend
npm install
npm run dev

# Frontend build, lint & tests
npm run typecheck
npm run lint
npm test
npm run build
```

---

## 6. Code Style Conventions

Backend handlers validate inputs at API boundaries via Pydantic v2, raise typed domain errors mapped to structured HTTP/WS error payloads, and never swallow exceptions silently:

```python
async def import_voxpersona(payload: VoxPersonaBundle, repo: VoiceRepository) -> VoiceProfileRecord:
    """Validate and persist an imported .voxpersona bundle without external service calls."""
    audio_bytes = decode_base64_audio(payload.reference_audio_base64, max_bytes=MAX_REF_AUDIO_BYTES)
    wav_path = await normalize_reference_wav(profile_id=payload.id, raw_audio=audio_bytes)
    return await repo.upsert_profile(payload=payload, wav_path=wav_path)
```

Frontend state uses typed Redux Toolkit slices and RTK Query endpoints:

```typescript
export interface VoiceProfile {
  id: string;
  name: string;
  source: 'voxpersona' | 'preset';
  language: string;
  compatibleEngines: string[];
}
```

---

## 7. Testing Strategy

- **Backend (`pytest` + `pytest-asyncio`)**:
  - `.voxpersona` import validation (valid bundle, corrupt base64, oversized payload, restart persistence).
  - `text_normalizer`: markdown, fenced code blocks, tables, URLs -> clean spoken strings.
  - `web-search` SSRF guard: rejects `127.0.0.1`, `169.254.169.254`, `10.0.0.0/8`, `file://` schemes; mocks `SearXNG` responses.
  - `orchestrator`: multi-turn tool loop, cancellation on interrupt event, memory compaction.
  - `vad` + `ws`: binary frame decoding, pre-roll retention, barge-in cancelling active task cleanly.
- **Frontend (`vitest` + `@testing-library/react`)**:
  - Redux slice state transitions (`voiceCallSlice`, `chatSlice`), RTK Query endpoint mocking, `.voxpersona` file validation, composer & citation rendering.
- **End-to-End Verification (`/verify`)**:
  - Real browser walkthrough (desktop + mobile viewport) checking chat streaming, `.voxpersona` upload/preview, search citation rendering, Voice Mode orb transitions, and zero console/network errors.

---

## 8. Boundaries

- **Always**:
  - Keep all API keys and LLM credentials strictly on backend (`config.py` / `.env`), never bundled into frontend build.
  - Keep 100% VoxPilot branding with zero third-party assistant names or copied proprietary assets.
  - Validate every URL in `fetch_page` against SSRF before network requests.
  - Propagate errors visibly to logs and client UI (`error` events / HTTP error JSON).
- **Ask First**:
  - Installing optional multi-GB neural weights (`chatterbox-turbo`, `qwen3-tts`, `large-v3-turbo`) automatically vs on-demand setup script.
  - Enabling multi-user authentication / login vs single-owner self-hosted PIN/token access.
- **Never**:
  - Implement in-app microphone voice cloning inside VoxPilot (cloning lives exclusively in VoxForge -> `.voxpersona` export).
  - Connect to or require a live VoxForge process at runtime.
  - Commit `.env`, API keys, or user `.voxpersona` audio files to git.
  - Expose unauthenticated public access when bound beyond `127.0.0.1` without an access token.

---

## 9. Out of Scope (Deferred to V2)

- **In-App Voice Cloning Studio**: Handled externally by VoxForge, which exports portable `.voxpersona` bundles imported into VoxPilot.
- **Camera / Screen Vision Streaming**: Sending live phone camera frames into multimodal LLMs (deferred until audio/text loop is rock-solid).
- **Multi-Tenant Auth & OAuth**: Full user accounts/RBAC (V1 targets single-owner or shared-token self-hosting).
- **Distributed Multi-Node GPU Workers**: Remote worker queue scaling (V1 runs single host or docker compose).
- **Wake Word Detection**: Always-on offline keyword spotting (`"Hey VoxPilot"`).

---

## 10. Open Questions

1. **CPU vs GPU Cloned Voice Priority**: On CPU-only servers/VPS, use `PocketTTS` (~100M, CPU real-time cloning, requires HF weight acceptance) as default clone engine with `Kokoro-82M`/`Piper` instant preset fallback; on 4 GB+ CUDA GPUs, use `Chatterbox-Turbo` (`fp16`) first with `Qwen3-TTS` for non-English profiles. Confirm? *(Recommended: Yes)*
2. **Self-hosted Web Search**: Default to `SearXNG` when `SEARXNG_URL` is configured, and fall back to built-in DuckDuckGo/HTML search when running natively without Docker? *(Recommended: Yes)*
3. **Access Security**: Include optional `VOXPILOT_ACCESS_TOKEN` / PIN gate in UI for exposing server over Tailscale/HTTPS to phones? *(Recommended: Yes)*
