# VoxPilot V3 Todo — Slice 1: Vision Image Input

Contract: [SPEC-V3.md](../SPEC-V3.md). Status boxes stay unchecked until code + checks + `/verify` are green.

## Task 1: Backend Attachment Validation & DB Migration
- [x] Add `backend/app/services/attachments.py` with limits, media-type/magic-byte validation, base64 decode, id generation, JSON parse helper.
- [x] DB `user_version` 3 migration: `messages.attachments_json`, `llm_models.supports_vision`; idempotent from V1/V2.
- [x] Repository stores/returns message `attachments`; `MessageOut` exposes `attachments`.
- **Verification:** `pytest tests/test_attachments.py`, `ruff`, `mypy`.

## Task 2: Model Vision Capability
- [x] `ModelCreate`/`ModelUpdate`/`ModelOut` + registry SQL/mapping support `supports_vision` (nullable boolean).
- [x] Manual model add, model update, discovery defaults, list output all handle capability.
- **Verification:** `pytest tests/test_llm_registry.py` + new vision capability assertions.

## Task 3: Multimodal Adapters & Orchestrator
- [x] Orchestrator builds OpenAI-style multimodal user content from stored history attachments; text-only history unchanged.
- [x] Anthropic adapter converts `image_url` data URLs to Anthropic base64 image blocks; OpenAI-compatible adapter passes blocks through.
- [x] Image-only first turn gets a sensible auto-title; system prompt mentions image inspection.
- **Verification:** `pytest tests/test_llm_adapters.py tests/test_orchestrator_vision.py`.

## Task 4: WS Ingress & Guardrails
- [x] `text_turn` accepts `attachments`; validates before persisting; emits `INVALID_ATTACHMENT` on failure.
- [x] Reject attachments when resolved model has `supports_vision === false` with `MODEL_VISION_UNSUPPORTED`.
- [x] `_start_turn` persists attachments, transcript echoes them; text-only/voice paths unchanged.
- **Verification:** `pytest tests/test_vision_ws.py`.

## Task 5: Frontend Vision Input
- [x] Types + helper for reading/validating/resizing images and data-URL conversion.
- [x] Composer: attach button, camera input (`capture="environment"`), paste-to-attach, previews with remove, client limits/errors, provider-send disclosure, disabled controls when active model has `supports_vision === false`.
- [x] Send attachments over WS; append transcript attachments in chat slice; render user images in MessageBubble; persist on reload via conversation GET.
- [x] Settings → Models vision capability badge/edit + Model Picker vision badge.
- **Verification:** `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`.

## Task 6: Docs & End-to-End Verification
- [x] Update `SPEC-V2.md` §14 cross-link, `README.md` vision/privacy note, `spec/capability-map-v3.md`.
- [x] Extend mock server to parse multimodal payloads and report received image media types/count.
- [x] Run `/verify` in real Chromium: capability edit, attach + send + mock proof, reload persistence, unsupported-model guard, mobile viewport, zero console errors; save `verify/v3-step-*.png`.
- [x] Full backend + frontend check suite green.

---

# VoxPilot V3 Todo — Slice 2: Live Screen Share, Vision Probe, Persona Prompt & Showcase Pack

Contract: [SPEC-V3.md](../SPEC-V3.md#slice-2-capability-gated-live-screen-share-vision-probe-persona-prompt--showcase-pack).

## Task 7: Backend Bug Fixes, DB v4 & Vision Probe
- [x] Fix `llm_adapters._raise_for_response` label check (`self.kind == "anthropic"`).
- [x] Replace `HTTP_422_UNPROCESSABLE_ENTITY` with `HTTP_422_UNPROCESSABLE_CONTENT` in `conversations.py` and `settings.py`.
- [x] DB `user_version` 4 migration: `conversations.system_prompt TEXT NOT NULL DEFAULT ''`; wire through models/repo/conversations router.
- [x] Add `supports_vision` to `LLMRegistry.set_model_fields`.
- [x] Add stdlib 32×32 PNG generator + `LLMAdapter.probe_vision` + `POST /api/providers/{id}/models/{model_id:path}/probe-vision`.
- **Verification:** failing tests written first (RED), then `pytest`, `ruff`, `mypy` green.

## Task 8: Ephemeral Live Frames, History Windowing, Compaction & Export
- [x] Add `ephemeral_frames` parameter + latest-visual-turn history windowing + `system_prompt` injection + rolling `SUMMARY_SYSTEM_PROMPT` compaction + `search_ms` / `ephemeral_frame_source` metrics in `orchestrator.py`.
- [x] Add WS `set_live_frame`, `clear_live_frame`, `text_turn.ephemeral_frames`, strict `supports_vision === true` gate (`SCREEN_SHARE_UNSUPPORTED`), auto-clear on model change (`SCREEN_SHARE_STOPPED`), `stt_ms` & `speech_audio_seconds` in `ws.py`.
- [x] Add `GET /api/conversations/{id}/export?format=md|json`.
- **Verification:** TDD tests for strict gate, non-persistence, windowing, compaction, export, `stt_ms`/`search_ms`; `pytest`, `ruff`, `mypy` green.

## Task 9: Frontend Live Screen/Camera Share, Presets, Waterfall & Persona UI
- [x] Add `liveFrameSlice` (RTK) + `LiveCaptureManager` (`getDisplayMedia`, camera `getUserMedia`, 1280 px JPEG downscale, 16×16 luma diff, `track.onended`).
- [x] Update WS client + `useVoxPilotSession` to send/clear live frames, pass `ephemeral_frames`, handle `SCREEN_SHARE_STOPPED` / `live_frame_ack`, track cumulative `sessionMetrics` in `chatSlice`.
- [x] Add `probeVision`, `exportConversation`, `system_prompt` API bindings in `api.ts`.
- [x] Update `Composer` + `VoiceOrbOverlay` with capability-gated Screen Share / Camera controls, live PiP preview (Pause / Pin / Stop), disclosure notice, and auto-stop on model change.
- [x] Update `ModelsTab` with 1-click presets (Ollama, LM Studio, vLLM, OpenRouter, Anthropic) and **Test vision** probe button.
- [x] Update `DiagnosticsTab` with visual Latency Waterfall stacked bar + `$0.00/min` speech savings estimate card.
- [x] Add Persona System Prompt editor + Markdown/JSON export buttons in `SettingsModal` (General tab).
- **Verification:** TDD Vitest tests, `typecheck`, `lint`, `test`, `build`.

## Task 10: Showcase & Reliability Pack
- [x] Fix `run.ps1` root `.env` loading without changing `backend/data` CWD.
- [x] Add Vite `manualChunks` in `frontend/vite.config.ts` to remove >500 kB chunk warning.
- [x] Add `.github/workflows/ci.yml` (backend + frontend checks).
- [x] Add `docs/architecture.svg` and update `README.md` + `AGENTS.md` (fix stale `tier_2_entry_gpu`).
- **Verification:** clean builds, full suites green, YAML valid, SVG valid.

## Task 11: Code Review & End-to-End Browser Verification
- [x] Multi-axis review of changes (correctness, simplicity, architecture, security, performance).
- [x] Run `/verify` in real Chromium against live backend + mock vision/chat provider: Vision Probe button, strict screen-share gating (`false`/`null` disabled, `true` enabled), live screen-share frame mock test (`ephemeral_frames`, non-persisted on reload vs pinned snapshot persisted), persona system prompt, latency waterfall + `$0/min` ledger, export download, provider preset quick-add, mobile viewport check, zero console errors. Save `verify/v3s2-step-*.png`.
- [x] Re-run final backend + frontend suites only after any fixes.
