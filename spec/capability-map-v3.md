# Capability Map: VoxPilot — V3

> Companion to [SPEC-V3.md](../SPEC-V3.md). Prior maps: [capability-map.md](capability-map.md), [capability-map-v2.md](capability-map-v2.md).

## Slice 1: Vision Image Input

| Module ID | Responsibility | Depends On |
|---|---|---|
| `attachments` | Validate `text_turn` image attachments (max 4/turn, 4 MB/image, 8 MB/turn, PNG/JPEG/WebP/GIF magic-byte match, base64 decode), generate `att-<12 hex>` ids, structured `AttachmentError` without echoing bytes, defensive `attachments_json` parse | — |
| `db-v3` | `PRAGMA user_version` 3 migration adding `messages.attachments_json` and `llm_models.supports_vision`; idempotent from V1/V2; repository persist/read of message attachments | — |
| `llm-registry` | Nullable `supports_vision` on model CRUD/output (`true`/`false`/`null`); manual add, patch, discovery and list handling | `db-v3` |
| `llm-adapters` | OpenAI-compatible passes multimodal content arrays through; Anthropic converts `image_url` base64 data URLs into `image` base64 source blocks; text-only messages remain plain strings | — |
| `orchestrator` | Builds OpenAI-style multimodal user content from stored history attachments; image-only first turns get an auto-title; system prompt mentions inspecting attached images; image history persists across later turns | `db-v3`, `llm-adapters` |
| `realtime-gateway` | `text_turn` accepts optional `attachments` and empty `text` with attachments; validates pre-persist (`INVALID_ATTACHMENT`); rejects when resolved model has `supports_vision === false` (`MODEL_VISION_UNSUPPORTED`); persists with user message; echoes attachments in `transcript` and conversation GET | `attachments`, `llm-registry`, `orchestrator` |
| `web-pwa` | Composer attach/camera/paste with previews, remove, client limits/errors, provider-send disclosure, disabled controls for `supports_vision === false`; image rendering + lightbox in message bubbles; Redux pending attachment state; Settings → Models vision capability badge/edit; Model Picker vision badge/warning; transcript attachment dispatch | `realtime-gateway` |

## Slice 2: Live Screen Share, Vision Probe, Persona Prompt & Showcase Pack

| Module ID | Responsibility | Depends On |
|---|---|---|
| `db-v4` | `PRAGMA user_version` 4 migration adding `conversations.system_prompt`; idempotent from V1/V2/V3 | `db-v3` |
| `vision-probe` | Tiny stdlib PNG generator + `LLMAdapter.probe_vision` + `POST /api/providers/{id}/models/{model_id}/probe-vision`; `supports_vision` added to `set_model_fields` | `llm-registry`, `llm-adapters` |
| `live-frames` | RAM-only TTL live frame buffer on `_RealtimeSession`, `set_live_frame` / `clear_live_frame` / `text_turn.ephemeral_frames`, strict `supports_vision === true` gate (`SCREEN_SHARE_UNSUPPORTED`), auto-clear on model change (`SCREEN_SHARE_STOPPED`) | `attachments`, `realtime-gateway` |
| `orchestrator-v3` | Latest-turn image windowing, ephemeral frame injection (non-persisted), rolling `SUMMARY_SYSTEM_PROMPT` compaction, `system_prompt` injection, `search_ms` / `ephemeral_frame_source` metrics | `db-v4`, `live-frames` |
| `conversation-export` | `GET /api/conversations/{id}/export?format=md|json` excluding base64 blobs by default | `db-v4` |
| `live-capture-ui` | `LiveCaptureManager` (`getDisplayMedia` + camera `getUserMedia`, 1280px JPEG downscale, 16×16 luma diff, `track.onended`), Redux `liveFrameSlice`, Composer + VoiceOrbOverlay controls & PiP preview, Pin snapshot action | `live-frames` |
| `diagnostics-and-persona-ui` | Provider quick-add presets & Vision Probe button in `ModelsTab`; Latency Waterfall + `$0.00/min` savings ledger in `DiagnosticsTab`; Persona System Prompt & Markdown/JSON export in `SettingsModal` | `vision-probe`, `orchestrator-v3`, `conversation-export` |
| `showcase-pack` | Fix `run.ps1` root `.env` loading, `HTTP_422_UNPROCESSABLE_CONTENT`, `AGENTS.md` tier label, Vite `manualChunks`, `.github/workflows/ci.yml`, `docs/architecture.svg`, README updates | — |

## Build Order

1. `attachments`, `db-v3` → `llm-registry` → `llm-adapters`
2. `orchestrator` → `realtime-gateway` → `web-pwa`
3. Docs/mock/verification + full `/verify` E2E
4. `db-v4` + `vision-probe` → `live-frames` + `orchestrator-v3` + `conversation-export`
5. `live-capture-ui` + `diagnostics-and-persona-ui` → `showcase-pack`
6. Full checks + code review + `/verify` E2E in Chromium

## Cross-Cutting Rules

- Images are explicit user attachments only; local SQLite storage and history-backed visual context.
- Image bytes go only to the active LLM provider/model; never to STT/TTS/Edge/remote speech.
- Attachment errors never echo image bytes; no new dependencies or external vision/OCR services.
- Redux Toolkit + RTK Query only for frontend state; clean-room identity preserved.
