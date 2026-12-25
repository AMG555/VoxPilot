# Task Checklist: VoxPilot — V2

> Plan for [SPEC-V2.md](../SPEC-V2.md). All tasks are implemented and verified; V1 baseline stayed green throughout (36 backend tests before V2; 92 backend tests and frontend typecheck/lint/vitest/build after V2).

## Task 1: V2 Foundation — DB Migrations, Settings, Secret Vault & 4-Tier Hardware Profiler
**Description:** Add idempotent `PRAGMA user_version` migration (`1 -> 2`) creating `llm_providers`, `llm_models`, `secrets`, `engine_install_jobs`, and new `conversations`/`messages` columns. Add Fernet secret vault (`VOXPILOT_SECRET_KEY` or `data/.voxpilot.key`) and typed settings helpers. Upgrade `services/hardware.py` to mirror VoxForge's four tiers (`tier_1_minimal`, `tier_2_standard`, `tier_3_pro`, `tier_4_enterprise`) with SIMD + accelerator probes and tier labels; keep real probes only (no fabricated GPUs).
**Acceptance criteria:**
- [x] Fresh DB creates V2 schema; V1 DB upgrades in place idempotently without data loss.
- [x] Secrets encrypt/decrypt round-trip; key file created with restrictive permissions; no secret in logs/responses.
- [x] Hardware tier boundaries match VoxForge criteria exactly (8 GB VRAM + 16 GB RAM; 4 GB VRAM or 12 GB RAM; AVX2/NEON or 6 GB RAM; else minimal).
- [x] `HardwareProfile` includes `tier_label`, `simd`, `recommended_tts_engines`, and V1 fields needed by UI.
- [x] Frontend hardware tier types updated; existing tests adapted.
**Verification:**
- [x] `pytest tests/test_system_and_db.py tests/test_hardware_tiers.py tests/test_secrets_vault.py` passes.
- [x] `ruff check app tests`, `mypy app` pass.
**Dependencies:** None
**Estimated scope:** Medium (5 files)

## Task 2: LLM Provider & Model Registry with Adapters
**Description:** Implement `services/llm_registry.py` + `services/llm_adapters.py` (OpenAI-compatible `/v1/chat/completions` + `/models`; Anthropic `/v1/messages`), provider CRUD/test/discovery APIs, manual model entry, write-only API key handling, env-default seeding from V1 `LLM_*` settings, capability learning (`supports_tools`, `supports_stream_usage`, streaming/buffered fallback), and structured sanitized errors.
**Acceptance criteria:**
- [x] `GET/POST/PATCH/DELETE /api/providers`, `/test`, `/models/refresh`, manual model add, `GET /api/models`, `PUT /api/settings/llm` work with access-token auth.
- [x] Provider responses expose only `api_key_source`/`has_api_key`; keys never returned or logged.
- [x] Deleting the global-default provider returns `409 PROVIDER_IN_USE`; deleting a referenced provider resets conversations to inherit default.
- [x] Existing V1 env config seeds `env-default` only when registry is empty; after that SQLite wins.
- [x] Mocked HTTP tests cover discovery, connection test, auth failure, streaming SSE, tool-unsupported 400 learning retry.
**Verification:**
- [x] `pytest tests/test_llm_registry.py tests/test_llm_adapters.py` passes.
- [x] `ruff check app tests`, `mypy app` pass.
**Dependencies:** Task 1
**Estimated scope:** Medium (5 files)

## Task 3: Orchestrator Model Selection, Capability-Aware Tools & Conversation Wiring
**Description:** Refactor `AgentOrchestrator` to resolve selected provider/model per turn (conversation override > global default > env seed), use adapter selection, skip/retry tools based on capabilities with `notice`, record resolved provider/model and `pricing_known` telemetry, and accept language directive. Add `PATCH /api/conversations/{id}` and WS `set_config`/`session_ready`/`config_updated` fields for model/provider/language; persist message metadata.
**Acceptance criteria:**
- [x] Model switches between turns in one conversation; selection persists across reload/restart.
- [x] Tool-less model retries once without tools and emits `MODEL_TOOLS_UNSUPPORTED`; known `supports_tools=0` skips tools upfront.
- [x] Unknown pricing reports `pricing_known: false` and `llm_cost_usd: null`; known pricing computes cost from selected model rates.
- [x] Invalid provider/model/language in REST or WS returns structured `422`/`INVALID_CONFIG` without mutating session.
- [x] Existing chat, tool loop, compaction, cancellation tests remain green.
**Verification:**
- [x] `pytest tests/test_orchestrator_tools.py tests/test_ws_protocol.py tests/test_conversations.py` passes.
- [x] `ruff check app tests`, `mypy app` pass.
**Dependencies:** Task 2
**Estimated scope:** Medium (5 files)

## Checkpoint: After Tasks 1-3
- [x] Provider/model registry, migration, secrets, hardware tiers, and per-conversation model selection are green and covered by tests.

## Task 4: Language Resolver, Script Detection & Prompt Directive
**Description:** Implement `services/language.py` with BCP-47 normalization, default-region map, Unicode script detection (all scripts in SPEC-V2 §6, mixed-script counting, Latin `und`), directive/STT/script/conversation/default resolution, `language_matches`, and language display names. Wire into WS voice/typed turns and orchestrator system prompt; emit BCP-47 `transcript.language` + `language_source`; persist `conversations.last_language` and message language.
**Acceptance criteria:**
- [x] Script detection covers Malayalam, Devanagari, Bengali, Gurmukhi, Gujarati, Odia, Tamil, Telugu, Kannada, Sinhala, Thai, Arabic, Hebrew, Cyrillic, Greek, Hangul, Kana, Han; Latin returns `und`.
- [x] Explicit directive overrides STT/script; typed Latin auto uses conversation language then `en-US`; voice turn uses STT language when probability >= 0.5.
- [x] LLM prompt and TTS target receive the same resolved tag; `transcript` and `assistant_done` expose it.
- [x] Invalid directive tags rejected with `INVALID_LANGUAGE_TAG`.
**Verification:**
- [x] `pytest tests/test_language.py tests/test_ws_protocol.py` passes.
- [x] `ruff check app tests`, `mypy app` pass.
**Dependencies:** Task 1
**Estimated scope:** Medium (4 files)

## Task 5: TTS Capability Registry, Language-Aware Router & Local Clone Adapters
**Description:** Add `TTSCapabilities` + curated engine catalog metadata, extend `TTSEngine` with `language` parameter/capabilities, implement `TTSEngineRouter.resolve` (clone exact, cross-lingual clone, language fallback local/Edge/remote, strict block, preset mismatch/unavailable, preferred engine, per-language catalog priority), emit `voice_route` before audio, store route JSON, extend preview endpoint headers/cache/503, add `VoiceProfileOut` additive fields (`available_engines`, `fallback_only`), and add the missing local clone adapters: OmniVoice (optional sidecar/local, restricted CC-BY-NC metadata), IndicF5 (351M, MIT, gated HF weights, 11 Indic languages incl. Malayalam), and Chatterbox-Nano (110M, MIT, English CPU). Qwen3-TTS catalog declares only its 10 supported languages; Malayalam/Hindi/Arabic never route to it.
**Acceptance criteria:**
- [x] Cloned profile + supported target language routes to clone engine; unsupported/missing clone engine routes to matching preset with `mode: "fallback"` + reason + notice.
- [x] Language-scope guard tests: `ml-IN` never selects `qwen3-tts`/`chatterbox-*`/`pocket-tts`; selects `indicf5` before restricted `omnivoice`; `hi-IN`/`ar-SA` select `indicf5`/`chatterbox-multilingual`; `en-US` can select `chatterbox-nano` on CPU.
- [x] `voice_fallback_mode="strict"` returns `VOICE_FALLBACK_BLOCKED` (WS error / preview 503) with no audio.
- [x] Preset language mismatch routes to target-language preset, never reads mismatched language text silently.
- [x] `voice_route` emitted once per turn before first binary audio frame and persisted on assistant message.
- [x] Preview cache key includes language/resolved voice/engine; headers expose route.
- [x] Existing TTS router tests updated and green; OmniVoice/IndicF5/Chatterbox-Nano no longer advertised without adapters; Piper `ml_IN-arjun-medium` listed as local Malayalam preset fallback.
**Verification:**
- [x] `pytest tests/test_tts_routing.py tests/test_ws_protocol.py tests/test_voxpersona_import.py` passes.
- [x] `ruff check app tests`, `mypy app` pass.
**Dependencies:** Task 4
**Estimated scope:** Large (7 files)

## Task 6: Edge TTS Provider & OpenAI-Compatible TTS Adapter
**Description:** Implement optional `edge-tts` adapter (`[edge]` extra: `edge-tts`, `soundfile`) with bundled ~130-locale voice catalog (derived from VoxForge table), MP3→PCM16 24 kHz decode, cross-script segmentation for mixed text, timeout/error handling, and virtual `edge:<ShortName>` preset voices exposed only when `edge_tts_enabled=true`. Implement optional `openai-compatible-tts` adapter with configured `voice_map`, server-side key, WAV/MP3 decode. Ensure both declare `supports_cloning=false` and are never passed `.voxpersona` reference audio.
**Acceptance criteria:**
- [x] Edge TTS disabled by default; enabling requires explicit settings toggle; UI/API disclosure states presets only, no cloning, text leaves host.
- [x] Edge voices list by locale/gender without network; adapter synthesizes mocked audio, decodes to PCM16, resamples 24 kHz, surfaces missing extra/network/decode errors.
- [x] Mixed Malayalam/Latin text uses gender-matched cross-script Edge voices (test case).
- [x] Remote TTS adapter sends correct request shape, selects voice by locale/default, stores key server-side, decodes response; `supports_cloning=false`.
- [x] Router never selects Edge/remote TTS as a clone engine.
**Verification:**
- [x] `pytest tests/test_edge_tts.py tests/test_remote_tts.py tests/test_tts_routing.py` passes.
- [x] `ruff check app tests`, `mypy app` pass.
**Dependencies:** Task 5
**Estimated scope:** Medium (5 files)

## Task 7: STT Registry & Optional Remote Rescue
**Description:** Add `STTEngine` capability contract and optional `remote-openai-stt` adapter (`/audio/transcriptions`), rescue policy (uncertain/empty/unavailable + min audio duration only), timeout/cancellation, failure fallback with notice, metrics fields (`stt_engine`, `stt_remote_rescue`), and settings redaction (`remote_stt`, `stt_remote_rescue`). Local faster-whisper remains default.
**Acceptance criteria:**
- [x] Confident local transcripts never trigger remote calls; uncertain/empty/unavailable with rescue enabled do.
- [x] Remote failure keeps local transcript and emits `STT_REMOTE_RESCUE_FAILED`; local unavailable + remote failure emits `STT_UNAVAILABLE`.
- [x] Rescue cancelled on barge-in; no stale turn starts after interrupt.
- [x] API key stored encrypted/write-only; `GET /api/settings` redacts it.
- [x] `GET /api/system/info` exposes rescue enabled state.
**Verification:**
- [x] `pytest tests/test_stt.py tests/test_ws_protocol.py` passes.
- [x] `ruff check app tests`, `mypy app` pass.
**Dependencies:** Task 4
**Estimated scope:** Medium (4 files)

## Checkpoint: After Tasks 4-7
- [x] Language resolution, TTS clone/fallback routing, Edge/remote TTS, and STT rescue are green and covered by unit/protocol tests.

## Task 8: Engine Catalog & On-Demand Weight Installer
**Description:** Add validated `backend/app/data/engines.json` catalog (capabilities, languages, tiers, licenses, restricted flags, weights with HTTPS URLs/SHA-256/size, gated manual reasons) covering `kokoro`, `piper` (incl. `ml_IN-arjun-medium`), `pocket-tts`, `chatterbox-nano`, `chatterbox-turbo`, `chatterbox-multilingual`, `qwen3-tts` (0.6B/1.7B), `indicf5` (gated MIT), `omnivoice` (restricted CC-BY-NC), `edge-tts`, and `openai-compatible-tts`. Implement runtime availability detection (`GET /api/engines`) and async install jobs (disk check, streamed download, progress, SHA-256 verify, atomic move, cancel/cleanup, restricted license ack). No pip/shell execution; no auto-download.
**Acceptance criteria:**
- [x] Catalog schema validated at startup; every engine referenced by voice compatibility exists.
- [x] Install requires explicit request; restricted engines require `accept_restricted_license=true`; gated weights (IndicF5, Pocket TTS cloning) return manual instructions.
- [x] Language scope in catalog matches upstream: Qwen3-TTS lists 10 languages; IndicF5 lists 11 Indic languages; Chatterbox-Nano/Turbo list English; Chatterbox Multilingual lists 23; OmniVoice lists its 600+ set.
- [x] Checksum mismatch fails with `CHECKSUM_MISMATCH` and removes temp files; cancel cleans partial files; disk-space shortage fails before download.
- [x] Non-allowlisted/HTTP URLs rejected; engine id path traversal impossible.
- [x] Startup/import never triggers downloads; missing Python package reports `missing_package` + install hint.
**Verification:**
- [x] `pytest tests/test_engine_catalog.py tests/test_engine_installer.py` passes.
- [x] `ruff check app tests`, `mypy app` pass.
**Dependencies:** Task 1, Task 5
**Estimated scope:** Medium (5 files)

## Task 9: Frontend Models & Settings (Redux Toolkit + RTK Query)
**Description:** Extend `frontend/src/app/api.ts` and types with provider/model/settings/engine endpoints and tags. Build top-bar model picker (search, grouped by provider, disabled reasons, manage link), Settings → Models (default picker, provider CRUD/test/discovery, manual model add, capability/pricing overrides, write-only key), and Settings → Speech & Language (language default, fallback mode, STT rescue + disclosure, preferred TTS engine, Edge TTS toggle + disclosure, remote TTS).
**Acceptance criteria:**
- [x] RTK Query manages all server state; UI-only state in typed Redux slices; no alternate state library.
- [x] Provider keys are write-only in UI (placeholder indicates stored; never displayed).
- [x] Selecting model updates active conversation/global default and persists after reload; errors shown inline.
- [x] Edge TTS and remote STT/TTS toggles show explicit privacy/quality disclosures and stay off by default.
- [x] Strict TypeScript, lint, and component tests pass.
**Verification:**
- [x] `npm run typecheck`, `npm run lint`, `npm test`, `npm run build` pass.
**Dependencies:** Task 2, Task 3, Task 6, Task 7
**Estimated scope:** Large (7 files)

## Task 10: Frontend Language Pill, Voice Library Multilingual UX & Installer UI
**Description:** Add top-bar language pill (Auto + common languages + BCP-47 entry) wired to conversation directive; update Voice Library with `Clone ready` / `Fallback only` badges, language tags, Edge/remote preset groups, preview route headers notice; render `voice_route` fallback banners in chat and Voice Mode; add Settings → Engines tab with hardware tier card, engine cards, license/consent modal, gated manual instructions, install progress/cancel polling; show `pricing_known`, resolved model, STT/TTS route in diagnostics.
**Acceptance criteria:**
- [x] Language pill updates directive and persists; typed non-Latin turns show resolved language in captions/transcript.
- [x] Cloned voices show correct badge from `available_engines`; fallback banner displays requested/resolved voice, language, reason, notice; dismissible.
- [x] Edge voices only appear when enabled and are clearly labeled preset; never shown as cloned.
- [x] Engine cards show tier compatibility, size, license, restricted consent, progress/cancel; no download starts without user action.
- [x] Existing import/preview/delete/chat/voice-call flows remain functional; responsive mobile layout holds.
**Verification:**
- [x] `npm run typecheck`, `npm run lint`, `npm test`, `npm run build` pass.
**Dependencies:** Task 8, Task 9
**Estimated scope:** Large (7 files)

## Checkpoint: After Tasks 8-10
- [x] Backend installer/catalog and all new frontend flows are green; full unit test suites pass.

## Task 11: Documentation, Migration Notes & End-to-End Verification (`/verify`)
**Description:** Update `.env.example`, `README.md`, `SPEC.md` cross-link, Docker assets if needed, third-party license notes for new optional deps; write migration notes (V1 tier IDs, env seed, DB auto-migration). Run full `/verify` in real Chromium per SPEC-V2 §13: provider setup, per-conversation model switch + reload, `.voxpersona` import + Malayalam routing/fallback banner, Edge TTS disabled/enabled + preset labeling, installer consent/progress/cancel, remote STT rescue with mock endpoint, mobile viewport; save `verify/v2-step-*.png`; inspect console/network for zero red errors.
**Acceptance criteria:**
- [x] Docs accurately describe V2 behavior, Edge TTS clone boundary, privacy toggles, hardware tiers, and migration.
- [x] Zero third-party assistant/product brand names in V2 docs/UI/code.
- [x] All backend (`pytest`, `ruff`, `mypy`) and frontend (`typecheck`, `lint`, `vitest`, `build`) checks pass.
- [x] `/verify` report table with screenshots and zero red console errors before declaring done.
**Verification:**
- [x] Full check suite + `/verify` report with `verify/v2-step-*.png`.
**Dependencies:** Tasks 1-10
**Estimated scope:** Medium (docs + verification)
