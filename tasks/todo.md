# Task Checklist: VoxPilot — V1

## Task 1: Backend Skeleton, Hardware Profiler & SQLite Schema
**Description:** Set up `backend/` Python package, typed `pydantic-settings` config, startup CPU/RAM/CUDA/MPS hardware profiler, SQLite (`aiosqlite` WAL) schema & repositories, optional `VOXPILOT_ACCESS_TOKEN` middleware, and `/api/system/health` + `/api/system/hardware` endpoints.
**Acceptance criteria:**
- [ ] `config.py` validates env config with explicit defaults and zero hardcoded secrets.
- [ ] `hardware.py` probes CPU/RAM/VRAM and computes placement tier (`tier_1_cpu`, `tier_2_entry_gpu`, `tier_3_pro_gpu`).
- [ ] `database.py` creates `conversations`, `messages`, `citations`, `voice_profiles`, `app_settings` tables idempotently in WAL mode.
- [ ] Access token guard enforces Bearer / query WS auth only when `VOXPILOT_ACCESS_TOKEN` is configured.
**Verification:**
- [ ] `pytest tests/test_system_and_db.py` passes.
**Dependencies:** None
**Estimated scope:** Medium (5 files)

## Task 2: Standalone `.voxpersona` Importer & `/api/voices`
**Description:** Implement Pydantic schemas and `.voxpersona` importer validating base64 audio, normalizing to mono WAV under `data/voices/<id>/ref.wav`, storing profile metadata/transcript/embedding in SQLite, pre-warming speaker cache hook, and exposing list/import/delete/preview endpoints without calling VoxForge.
**Acceptance criteria:**
- [ ] Valid `.voxpersona` JSON imports cleanly via file upload or JSON body and persists across DB reopen.
- [ ] Invalid base64, unsupported magic bytes, or >25 MB payloads return `422` structured error JSON.
- [ ] Built-in preset voices cannot be deleted; imported `.voxpersona` voices delete cleanly with directory cleanup.
- [ ] `GET /api/voices/{id}/preview` returns audio bytes with cache headers.
**Verification:**
- [ ] `pytest tests/test_voxpersona_import.py` passes.
**Dependencies:** Task 1
**Estimated scope:** Medium (4 files)

## Checkpoint: After Tasks 1-2
- [ ] Foundation & `.voxpersona` tests pass cleanly.

## Task 3: Silero Neural VAD, Pre-Roll Buffer & Barge-In Gate
**Description:** Build `services/vad.py` processing 16 kHz PCM16 32 ms frames with a 400 ms pre-roll ring buffer, Silero ONNX model loading (plus clean RMS/energy fallback if model file is absent in CI), speech onset/tail detection, and stricter sustained-frame barge-in threshold when `assistant_speaking=True`.
**Acceptance criteria:**
- [ ] Pre-roll preserves 400 ms audio immediately prior to speech onset.
- [ ] Brief transient spike during assistant speech does not trigger barge-in; sustained speech >= 6 frames triggers `barge_in`.
- [ ] Silence tail (`550 ms` warm / `750 ms` first turn) finalizes utterance buffer cleanly.
**Verification:**
- [ ] `pytest tests/test_vad_barge_in.py` passes.
**Dependencies:** Task 1
**Estimated scope:** Small (2 files)

## Task 4: Open-Weight STT & Multi-Engine TTS with Speaker Cache
**Description:** Implement `services/stt.py` (`faster-whisper` in-memory decoding, confidence/no-speech gating, language normalization) and `services/tts/` (`TTSEngine` protocol, sentence/first-clause chunker, `PocketTTS`, `Chatterbox-Turbo`, `Qwen3-TTS`, `Kokoro-82M`, `Piper` adapters, speaker conditioning cache per `(profile_id, engine)`, graceful error/degradation reporting).
**Acceptance criteria:**
- [ ] First-clause chunker emits early opening clause (`10-50` chars) then sentence-aligned chunks (`45-240` chars) without splitting words.
- [ ] Engine router selects hardware-appropriate installed engine for `.voxpersona` vs preset voices and caches conditioned speaker state.
- [ ] Missing weights/engines log clear warning and propagate explicit status instead of silent failure.
**Verification:**
- [ ] `pytest tests/test_tts_routing.py tests/test_stt.py` passes.
**Dependencies:** Task 2
**Estimated scope:** Medium (5+ small files in `tts/`)

## Checkpoint: After Tasks 3-4
- [ ] Speech layer unit tests pass cleanly.

## Task 5: Web Search, SSRF-Safe Page Reader & Spoken Text Normalizer
**Description:** Build `services/search.py` supporting `SearXNG` JSON API (`SEARXNG_URL`) and built-in DuckDuckGo HTML fallback when SearXNG is absent, plus SSRF-hardened `fetch_page(url)` blocking private/loopback/metadata IPs. Build `services/text_normalizer.py` turning rich markdown/code/URLs into natural spoken text.
**Acceptance criteria:**
- [ ] `fetch_page` rejects `127.0.0.1`, `localhost`, `169.254.169.254`, RFC1918 private IPs, and non-HTTP(S) schemes before connecting.
- [ ] `web_search` returns normalized `SearchResult(title, url, domain, snippet)` from SearXNG or fallback HTML parser.
- [ ] `normalize_for_speech` strips markdown formatting, omits fenced code blocks with brief note, and simplifies raw URLs to domain names.
**Verification:**
- [ ] `pytest tests/test_search_ssrf.py tests/test_text_normalizer.py` passes.
**Dependencies:** Task 1
**Estimated scope:** Medium (4 files)

## Task 6: Streaming LLM Orchestrator, Tool Loop, Conversations API & WebSocket Hub
**Description:** Implement `services/orchestrator.py` (streaming `/v1/chat/completions` + Anthropic `/v1/messages` adapters, max 4 tool rounds for `web_search` / `fetch_page`, dual UI markdown + spoken TTS stream, rolling background memory compaction, token/cost telemetry), `routers/conversations.py`, and `routers/ws.py` binary/JSON WebSocket handler with clean cancellation on `interrupt`.
**Acceptance criteria:**
- [ ] Tool-calling loop invokes `web_search`, emits `tool_event` updates, streams markdown deltas, and persists citations in SQLite.
- [ ] `interrupt` cancels active LLM + TTS tasks cleanly without stale frames reaching the next turn.
- [ ] Binary frames (`0x01` client PCM16, `0x02` server PCM) decode/encode accurately alongside JSON control messages.
**Verification:**
- [ ] `pytest` (all backend tests), `ruff check app tests`, and `mypy app` pass.
**Dependencies:** Tasks 3, 4, 5
**Estimated scope:** Medium (5 files)

## Checkpoint: After Tasks 5-6
- [ ] Full backend test suite, linter, and typechecker pass.

## Task 7: Frontend PWA Scaffold, Redux Toolkit Store & RTK Query API
**Description:** Create `frontend/` with React 19, TypeScript (strict), Vite, Tailwind CSS, `vite-plugin-pwa`, Redux Toolkit store (`chatSlice`, `voiceCallSlice`, `voicesSlice`, `settingsSlice`), RTK Query endpoints (`/api/conversations`, `/api/voices`, `/api/system/hardware`), and optional access-token gate.
**Acceptance criteria:**
- [ ] Redux Toolkit + RTK Query manage all app & server state cleanly.
- [ ] Strict TypeScript compiles with zero errors.
**Verification:**
- [ ] `npm run typecheck` and `npm test` (slice tests) pass.
**Dependencies:** Task 6
**Estimated scope:** Medium (5 files)

## Task 8: Chat Workspace UI, Day Sidebar, Citations & `.voxpersona` Voice Modal
**Description:** Build desktop + mobile responsive chat UI: collapsible day-grouped `Sidebar`, top bar with voice/model selector & hardware badge, streaming markdown `MessageBubble` with syntax code block copy & clickable `CitationDrawer`, floating pill `Composer`, and `VoiceLibraryModal` with drag-and-drop `.voxpersona` uploader + preview player + `SettingsModal`.
**Acceptance criteria:**
- [ ] Zero third-party product references anywhere in UI text or code.
- [ ] Responsive mobile drawer (`100dvh`, safe-area padding) and keyboard-accessible controls.
- [ ] `.voxpersona` drag-and-drop upload validates `.voxpersona`/`.json` and updates voice list via RTK Query invalidation.
**Verification:**
- [ ] `npm run typecheck`, `npm run lint`, and component tests pass.
**Dependencies:** Task 7
**Estimated scope:** Medium (5 files)

## Task 9: Real-Time Voice Mode (`AudioWorklet`, Binary WS, Reactive Voice Orb)
**Description:** Implement `pcm-capture.worklet.ts`, `captureManager.ts` (echo cancellation, 16 kHz PCM16 framing), `playbackManager.ts` (scheduled Web Audio chunks + instant `< 50 ms` stop on barge-in), `wsClient.ts` (binary + JSON mux), `useWakeLock.ts`, and full-screen reactive `VoiceOrbOverlay` with animated `FluidOrbCanvas`, live captions toggle, mute button, and end-call button.
**Acceptance criteria:**
- [ ] AudioContext unlocks cleanly on call-start user gesture (iOS/Android Safari compatible).
- [ ] Voice Orb visually reflects `listening`, `thinking`, `searching`, `speaking`, and live audio amplitude.
- [ ] Interrupt button and barge-in immediately stop active audio playback nodes and emit `interrupt`.
**Verification:**
- [ ] `npm run typecheck`, `npm run lint`, `npm test`, and `npm run build` pass.
**Dependencies:** Task 8
**Estimated scope:** Medium (5 files)

## Task 10: Low-Cost Self-Host Deployment Assets & Documentation
**Description:** Add `docker-compose.yml` (VoxPilot + optional SearXNG + Caddy HTTPS for phones), `backend/Dockerfile`, `.env.example`, native `run.ps1` / `run.sh` launchers (working without Docker), and clean `README.md`.
**Acceptance criteria:**
- [ ] Native `run.ps1` / `run.sh` launch backend + frontend cleanly on local host without Docker.
- [ ] `README.md` documents `.voxpersona` workflow (VoxForge -> export -> import into VoxPilot), LLM cost control, and phone HTTPS setup with zero third-party brand mentions.
**Verification:**
- [ ] Static config validation and startup dry-run succeed.
**Dependencies:** Task 9
**Estimated scope:** Small (5 files)

## Checkpoint: Full Stack Build & Tests
- [ ] Backend `pytest`, `ruff`, `mypy` and Frontend `typecheck`, `lint`, `vitest`, `build` all green.

## Task 11: End-to-End Verification (`/verify`)
**Description:** Start backend + frontend dev/production servers, walk full user flows in real Chromium (desktop + mobile viewport): create chat, verify web search / chat rendering & error handling, open Voice Library & import sample `.voxpersona` bundle, open/close Voice Orb call overlay, inspect browser console for zero red errors, save `verify/step-*.png` screenshots, and report verification table.
**Acceptance criteria:**
- [ ] Every step verified with screenshot and zero red browser console errors.
**Verification:**
- [ ] Report verification table and screenshots before declaring complete.
**Dependencies:** Task 10
**Estimated scope:** Small (verification script + screenshots)
