# SPEC-V3 — VoxPilot After-V2 Slices

> Additive to [SPEC.md](SPEC.md) and [SPEC-V2.md](SPEC-V2.md). V3 work is sliced; items remain deferred until a slice ships and is verified.

## Slice 1: Optional Camera / Vision Image Input

### Goal

Let a user attach images (file picker, camera capture, or clipboard paste) to a chat turn when the selected chat model supports image input. Images stay local in the SQLite conversation store and are only sent to the configured LLM provider/model for that turn.

### Privacy & Boundaries

- Attaching an image is explicit user action; no background/camera capture. The camera input opens the OS picker via `accept="image/*" capture="environment"`.
- Image bytes are stored in the local conversation DB (`messages.attachments_json`) so history survives reload and later turns keep visual context.
- Image data is sent only to the active LLM provider/model, in the provider's native multimodal message format. It is never sent to STT/TTS/Edge/remote speech services.
- No external vision model, OCR service, or new dependency is added.
- API keys/secrets remain server-side; attachment error messages never echo image bytes.
- Clean-room identity preserved.

### Limits & Validation

| Rule | Value |
|---|---|
| Max images per turn | 4 |
| Max bytes per image (decoded) | 4 MB |
| Max total bytes per turn (decoded) | 8 MB |
| Allowed media types | `image/png`, `image/jpeg`, `image/webp`, `image/gif` |
| Magic-byte check | Must match declared media type (PNG, JPEG, WEBP RIFF/WEBP, GIF87a/89a) |
| Client resizing | Images larger than 1568 px on a side or > 1.5 MB are downscaled to JPEG (except GIF) when `createImageBitmap` is available |

Invalid requests are rejected before any user message is persisted, with a structured WS `error` (`code: "INVALID_ATTACHMENT"`).

### Model Capability

- `llm_models.supports_vision` (`INTEGER`, nullable) + `ModelCreate`/`ModelUpdate`/`ModelOut` field `supports_vision: bool | null`.
- `true` = vision supported; `false` = explicitly unsupported; `null` = unknown.
- If a turn carries attachments and the resolved model has `supports_vision === false`, reject before persisting with WS `error` `code: "MODEL_VISION_UNSUPPORTED"`.
- If `null`, attempt the multimodal request and surface upstream errors normally (`LLM_UPSTREAM_ERROR`).
- Settings → Models displays/edits the capability; Model Picker shows a Vision badge and disables attach controls when the active model is explicitly `false`.

### DB Migration (user_version 3)

- `messages.attachments_json TEXT NOT NULL DEFAULT '[]'`
- `llm_models.supports_vision INTEGER`
- Idempotent upgrade from V1/V2; V1/V2 rows untouched.

### Attachment Shape

```json
{
  "id": "att-<12 hex>",
  "media_type": "image/png",
  "data_base64": "<raw base64, no data URL prefix>",
  "size_bytes": 12345
}
```

### WS Contract (additive)

Client → server `text_turn`:

```json
{
  "type": "text_turn",
  "text": "What is in this photo?",
  "web_search": false,
  "speak": false,
  "attachments": [
    {"media_type": "image/png", "data_base64": "<raw base64>"}
  ]
}
```

- `text` may be empty when at least one attachment is present.
- Server → client `transcript` includes `attachments: Attachment[]` (echo/validated ids).
- REST `GET /api/conversations/{id}` returns `attachments` on messages.

### Provider Formatting

- OpenAI-compatible user message with attachments: content array of `{"type": "image_url", "image_url": {"url": "data:<media>;base64,<data>"}}` blocks plus an optional `{"type": "text", "text": "..."}` block.
- Anthropic user message with attachments: content array of `{"type": "image", "source": {"type": "base64", "media_type": "<media>", "data": "<data>"}}` blocks plus optional text blocks.
- Text-only turns remain plain string content (backward compatible).

### Error Codes (additive)

| Code | Surface | Meaning |
|---|---|---|
| `INVALID_ATTACHMENT` | WS `error` | Missing/invalid media type, bad base64, magic mismatch, too many images, or size limit exceeded |
| `MODEL_VISION_UNSUPPORTED` | WS `error` | Selected model explicitly declared `supports_vision=false` |

### Testing & Verification

- Backend: attachment validation (types/magic/base64/count/size/total), DB v3 migration + idempotent reconnect, model capability CRUD, OpenAI + Anthropic multimodal payloads, orchestrator history carries images, WS happy path + invalid attachment + unsupported model errors.
- Frontend: `typecheck`, `lint`, `vitest`, `build`; helper validation, Composer attachment/preview/send, MessageBubble image rendering, ModelsTab vision capability edit.
- `/verify` in real Chromium: set model Vision capability via Settings → Models, attach image via file input, send turn with mock provider, confirm mock actually received `image_url` data URL and reply reflects image count, reload conversation and confirm image persists, confirm attach disabled for `supports_vision=false` model, mobile viewport check, zero console errors; save `verify/v3-step-*.png`.

## Slice 2: Capability-Gated Live Screen Share, Vision Probe, Persona Prompt & Showcase Pack

> Additive to Slice 1. Keeps all Slice 1 contracts backward compatible.

### Goals

1. **Strict capability-gated Live Screen Share & Voice Call Live Camera**: share desktop/tab (`getDisplayMedia`) or phone camera frames (`getUserMedia`) into chat and Voice Call turns **only** when the resolved active model has verified `supports_vision === true`.
2. **1-click Vision Probe**: let users verify whether any discovered/manual model supports image input without guessing.
3. **Token & latency hygiene**: window historical images to the latest visual turn, wire rolling memory compaction, expose `stt_ms` / `search_ms` / `ephemeral_frame_source` metrics, and render a latency waterfall + `$0.00/min` speech savings ledger in Diagnostics.
4. **Per-conversation Persona Prompt & Export**: pair custom assistant instructions with imported `.voxpersona` voices and allow Markdown/JSON export.
5. **Repo reliability & showcase**: fix known audit bugs (`llm_adapters` Anthropic error label, `run.ps1` root `.env` handling, `HTTP_422_UNPROCESSABLE_CONTENT`, stale `AGENTS.md` tier label), add Vite chunk splitting, `.github/workflows/ci.yml`, and `docs/architecture.svg`.

### Strict Capability Gate (Live Screen Share & Live Camera)

- Unlike Slice 1 static image attachments (which allow `supports_vision === null`), **live screen share and live camera require `supports_vision === true`**.
- `false` and `null` both disable start controls in the UI and reject WS `set_live_frame` / `ephemeral_frames` with `SCREEN_SHARE_UNSUPPORTED`.
- Switching the active model to one without `supports_vision === true` clears server-side live frame memory, emits `notice` (`code: "SCREEN_SHARE_STOPPED"`), and stops client capture tracks immediately.
- Browser support check: `getDisplayMedia` availability is probed at runtime; unsupported browsers (e.g., many mobile browsers) disable Screen Share cleanly while still supporting Camera capture.

### Vision Probe Contract

`POST /api/providers/{provider_id}/models/{model_id:path}/probe-vision`

- Protected by `require_access_token`.
- Sends a 32×32 solid-red PNG (generated with stdlib `struct`/`zlib`) with `max_tokens=16`, `temperature=0`, `tools=None`, `stream=False`.
- Returns `200 OK`:
  ```json
  {
    "ok": true,
    "provider_id": "ollama",
    "model_id": "gemma3:4b",
    "supports_vision": true,
    "latency_ms": 412,
    "response_preview": "Red",
    "error": null,
    "persisted": true
  }
  ```
- HTTP `400`/`422` indicating unsupported vision/image blocks persists `supports_vision=false`.
- Transient network/5xx/401/403/404/429 errors return `ok: false, persisted: false` without overwriting existing capability state.
- `LLMRegistry.set_model_fields` allowlists `supports_vision` alongside `supports_tools` and `supports_stream_usage`.

### Ephemeral Live Frame WS Contract (additive)

Client → server:
- `{"type": "set_live_frame", "source": "screen" | "camera", "media_type": "image/jpeg" | "image/png" | "image/webp", "data_base64": "<raw base64>"}`
  - Validated with `validate_attachments` (size/magic/base64 checks).
  - Kept strictly in session RAM (`TTL = 30 s`), never persisted to SQLite.
  - Emits `live_frame_ack` (`source`, `size_bytes`) on success.
- `{"type": "clear_live_frame"}`
  - Clears session RAM frame and emits `live_frame_cleared`.
- `text_turn.ephemeral_frames` (optional, max 2): same validation & strict `supports_vision === true` gate; attached to that single LLM turn only and never persisted to `messages.attachments_json`.

Privacy invariants:
- Live frames are never written to SQLite unless the user explicitly clicks **Pin snapshot**.
- Live frames are never sent to STT, TTS, Edge TTS, or remote speech endpoints.
- Client performs on-turn snapshot capture (plus optional 16×16 luma diff indicator with ≥ 2.5 s throttle while active and unpaused); no idle LLM calls fire.

### Vision History Windowing & Rolling Compaction

- LLM payload keeps full image data only for the **most recent 1 user message** with stored `attachments` plus any current-turn `ephemeral_frames`.
- Older user messages with images are represented as `"[Earlier image omitted to save tokens]"` so long sessions keep flat token cost.
- When `len(history) >= COMPACT_THRESHOLD` (24) and either `summary` is empty or `len(history) % KEEP_RECENT_TURNS == 0`, orchestrator summarizes `history[:-KEEP_RECENT_TURNS]` with `SUMMARY_SYSTEM_PROMPT` (`tools=None`, `max_tokens=160`) and persists `conversations.summary`. Summary errors log a warning and never fail the user turn.

### DB Migration (`user_version` 4)

- `conversations.system_prompt TEXT NOT NULL DEFAULT ''` (max 4000 chars, idempotent from V1/V2/V3).
- Exposed on `ConversationSummaryOut`, `ConversationDetailOut`, `CreateConversationIn`, `UpdateConversationIn`.
- Appended to the LLM system prompt when non-empty.

### Export Endpoint

`GET /api/conversations/{conversation_id}/export?format=md|json`

- Auth-guarded. Returns attachment download (`Content-Disposition: attachment`).
- Markdown strips raw base64 image data into `[Attached image: <media_type>, <size> bytes]`.
- JSON returns conversation metadata and messages (omitting raw base64 blobs when `include_images` is false, default false).

### Enriched Turn Metrics (additive)

- `ms`: adds `stt_ms` and `search_ms` when applicable.
- `ephemeral_frame_source`: `"screen" | "camera" | null`.
- `speech_audio_seconds`: outgoing + STT audio seconds used for the UI's transparent estimated savings readout (`$0.006/min` STT + `$0.06/min` TTS metered baseline, explicitly labeled as estimate).

### Deferred After Slice 2

- Native mobile wrapper.
- Wake-word detection.
- Multi-tenant auth/OAuth/RBAC, billing, team quotas.
- Distributed multi-node GPU workers.
- Third-party engine plugin loading from UI.
- Message editing / branching / regeneration tree.
