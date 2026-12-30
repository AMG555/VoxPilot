# Spec: VoxPilot V2 — Provider-Agnostic Multilingual Voice Runtime

> Status: proposed V2 specification. V1 (current shipped code) is described in [SPEC.md](SPEC.md).
> License: AGPL-3.0-only. Companion capability map: [spec/capability-map-v2.md](spec/capability-map-v2.md). Task plan: [tasks/todo-v2.md](tasks/todo-v2.md).

## 1. Objective

VoxPilot V2 turns the V1 single-provider voice/chat assistant into an open, provider-agnostic voice runtime: bring any text LLM (local, free, lightweight, or cloud), bring `.voxpersona` cloned voices from VoxForge, and speak across as many languages as the installed speech engines support — without locking the user to one model vendor, one TTS engine, or one language.

### Product Pillars

1. **Model freedom**: add, test, and switch LLM providers and models in-app; pick a model per conversation; keys stay server-side.
2. **Standalone cloned voices**: `.voxpersona` bundles remain self-contained and run without any live VoxForge process. Voice cloning never moves into VoxPilot.
3. **Multilingual speech routing**: language-aware TTS/STT registry. Cloned voices use cross-lingual synthesis first, then a visible language fallback — never a silent wrong voice.
4. **Language control**: script detection for typed turns, STT language for spoken turns, plus an explicit per-conversation language directive.
5. **Optional remote speech**: Edge TTS as an optional multilingual **preset** provider (not a clone engine), optional OpenAI-compatible STT rescue, optional OpenAI-compatible TTS.
6. **Hardware-aware and lightweight**: mirror VoxForge's four hardware tiers, expose engine capabilities, and install optional weights only on explicit consent.
7. **Visible failure**: every fallback, missing engine, failed remote rescue, or unsupported tool emits a structured event, log line, and UI notice.

### Testable V2 Success Criteria

1. A user can add an OpenAI-compatible or Anthropic provider in the UI, discover/enter models, test the connection, and select a model globally or per conversation; after reload the selection persists; no API key is ever returned by an API or included in the frontend build.
2. A conversation can switch models between turns; the orchestrator uses the selected provider/model, and disables web-search tools with a visible notice when a model does not support tool calling.
3. Typing Malayalam, Hindi, Arabic, etc. resolves the turn language by script; speaking a language resolves it from STT; an explicit language directive overrides both; the LLM prompt and TTS target use the same resolved BCP-47 tag.
4. An imported `.voxpersona` profile on a supported cross-lingual clone engine speaks a different target language in the cloned voice; when no compatible clone engine is installed, the router falls back to a language/gender-matched preset (including Edge TTS when enabled) and emits `voice_route` with `mode: "fallback"` plus a UI badge; in strict mode it returns `VOICE_FALLBACK_BLOCKED` instead.
5. Edge TTS is disabled by default. When enabled with explicit consent, it exposes locale voices as presets and can serve fallback; it is never advertised or invoked as a cloning engine.
6. Local Whisper remains the default STT. Optional remote STT rescue runs only when enabled and the local transcript is uncertain/empty or local STT is unavailable; audio is never sent otherwise.
7. Hardware classification matches VoxForge's four tiers (`tier_1_minimal` … `tier_4_enterprise`). Optional engine weights are listed with size/license, require explicit consent, verify SHA-256, and are never downloaded automatically on startup or import.
8. V1 `.voxpersona` bundles (canonical VoxForge envelope and legacy flat shape), V1 `.env` config, access-token auth, WS binary frame tags, SSRF guard, and existing tests continue to pass after migration.

---

## 2. Invariants & Non-Goals

### Invariants (Never Break)

- **No live VoxForge dependency**: imported profiles stay fully usable if VoxForge is not installed/running.
- **No in-app microphone cloning**: VoxPilot imports `.voxpersona` bundles and speaks them; cloning stays in VoxForge.
- **Secrets stay server-side**: LLM/speech API keys are never sent to the browser, embedded in frontend bundles, or logged.
- **No silent fallback**: voice/engine/language/model fallbacks emit `voice_route`/`notice` events, structured HTTP errors, and logs.
- **Edge TTS cannot clone**: it is a preset/fallback provider only. `.voxpersona` reference audio is never passed to it as a clone request.
- **Remote speech is opt-in**: Edge TTS, remote STT rescue, and remote TTS are disabled by default and require configuration/consent; UI discloses when text/audio leaves the host.
- **No automatic multi-GB downloads**: weight installation is user-triggered, license-aware, checksum-verified, and cancellable.
- **Clean-room identity**: no third-party assistant/product brand names in code, comments, UI copy, configs, or docs.
- **AGPL-3.0-only** license and existing security boundaries (`fetch_page` SSRF validation, token auth on non-health routes, server-side keys).
- **WS binary tags stay unchanged**: `0x01` client PCM16, `0x02` server PCM with `[0x02][turn_id:u32][sample_rate:u32][pcm16]`.

### Non-Goals (V2)

- Multi-tenant accounts/OAuth/RBAC, billing, team quotas.
- Distributed GPU workers or remote inference cluster orchestration.
- Wake-word detection, camera/vision streaming, mobile native wrapper (later phase).
- In-app voice cloning or training/fine-tuning models.
- Edge TTS + DSP voice morphing approximation (possible future opt-in engine, explicitly labeled approximate; not part of V2 core).
- Arbitrary plugin execution from the UI (V2 ships a curated engine catalog with declared capabilities; third-party engines can be added in code later).

---

## 3. Architecture Overview

```text
+--------------------------------------------------------------------------+
| Web & Mobile PWA (React 19 + Redux Toolkit + RTK Query)                  |
|  - Top bar: Model picker | Language pill | Voice picker | Voice Call     |
|  - Settings: Providers & Models | Speech & Language | Engines | Diag     |
|  - Voice Library: cloned (badges) | local presets | Edge presets          |
|  - Voice Mode / chat: fallback badge, route notice, captions             |
+------------------------------------+-------------------------------------+
                                     | HTTPS REST + WSS (binary audio + JSON)
                                     v
+--------------------------------------------------------------------------+
| FastAPI Realtime Gateway + REST Routers                                  |
|  - /api/providers, /api/models, /api/settings, /api/engines, /api/voices |
|  - /api/conversations (PATCH model/language), /api/system/*, /ws         |
|                                                                          |
|  [turn-resolver]                                                         |
|    language -> model -> STT -> TTS resolution per turn                   |
|         |                                                                |
|         +--> [llm-registry] ---> provider adapters                       |
|         |        OpenAI-compatible /v1 | Anthropic /v1/messages          |
|         |        SQLite providers/models + encrypted secrets             |
|         |                                                                |
|         +--> [stt-router] ----> faster-whisper (local, default)          |
|         |                        remote OpenAI-compatible rescue (opt-in) |
|         |                                                                |
|         +--> [tts-router] ----> engine capability registry              |
|         |        clone path: cross-lingual clone -> language fallback   |
|         |        preset path: bound engine -> language fallback         |
|         |        engines: pocket/chatterbox/qwen3/omnivoice (local)     |
|         |                 kokoro/piper (local presets)                   |
|         |                 edge-tts (remote presets, opt-in)              |
|         |                 openai-compatible-tts (remote, opt-in)         |
|         |                                                                |
|         +--> [orchestrator] ---> streaming LLM + tools + dual output    |
|                                                                          |
|  [engine-installer]  catalog + SHA-256 + consent + jobs (data/models/)   |
|  [hardware-profiler] 4 tiers matching VoxForge + SIMD/VRAM detection     |
+--------------------------------------------------------------------------+
```

### Turn Resolution Order

1. **Language**: explicit conversation `language_directive` > STT language (voice turn) / script hint (typed turn) > conversation `last_language` > default `en-US`.
2. **Model**: conversation `llm_provider_id`/`llm_model` > global default provider/model > env-seeded default.
3. **STT** (voice only): local `faster-whisper`; optional remote rescue on uncertain/empty/unavailable local result.
4. **TTS**: requested voice + resolved language + available engines + `voice_fallback_mode`; produce a `TTSResolution` before synthesis; emit `voice_route`.
5. **Orchestrator**: runs with resolved model + language directive; streams markdown to UI and normalized chunks to TTS.

---

## 4. Data Model & Migrations

### Migration Strategy

- Use `PRAGMA user_version` with idempotent migration functions in `backend/app/db/database.py` (`0 -> 1` is existing schema, `1 -> 2` adds V2 tables/columns).
- `ALTER TABLE ... ADD COLUMN` only after checking `PRAGMA table_info(...)`; V1 data is preserved in place.
- Existing `app_settings` table stores JSON values keyed by setting name.
- `voice_profiles` schema is unchanged; V2 importer metadata (`voxpersona_*` keys) continues to live in `metadata_json`.

### New Tables

```sql
CREATE TABLE IF NOT EXISTS llm_providers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('openai_compatible', 'anthropic')),
    base_url TEXT NOT NULL,
    api_key_env TEXT,                       -- optional env var name reference
    enabled INTEGER NOT NULL DEFAULT 1,
    supports_model_discovery INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS llm_models (
    provider_id TEXT NOT NULL REFERENCES llm_providers(id) ON DELETE CASCADE,
    model_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    context_window INTEGER,
    supports_tools INTEGER,                 -- NULL = unknown, 0/1 = declared or learned
    supports_streaming INTEGER NOT NULL DEFAULT 1,
    supports_stream_usage INTEGER NOT NULL DEFAULT 1,
    input_cost_per_1m REAL,
    output_cost_per_1m REAL,
    source TEXT NOT NULL CHECK(source IN ('discovered', 'manual')),
    enabled INTEGER NOT NULL DEFAULT 1,
    discovered_at TEXT,
    PRIMARY KEY(provider_id, model_id)
);

CREATE TABLE IF NOT EXISTS secrets (
    key TEXT PRIMARY KEY,                   -- e.g. 'llm_provider:<id>', 'remote_stt', 'remote_tts'
    ciphertext TEXT NOT NULL,               -- Fernet token, never returned by API
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS engine_install_jobs (
    id TEXT PRIMARY KEY,
    engine_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN
        ('queued', 'downloading', 'verifying', 'installing', 'ready', 'failed', 'cancelled')),
    progress_pct INTEGER NOT NULL DEFAULT 0,
    bytes_downloaded INTEGER NOT NULL DEFAULT 0,
    bytes_total INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    error TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
```

### Column Additions

```sql
-- conversations
ALTER TABLE conversations ADD COLUMN llm_provider_id TEXT;          -- NULL = global default
ALTER TABLE conversations ADD COLUMN llm_model TEXT;                -- NULL = global default
ALTER TABLE conversations ADD COLUMN language_directive TEXT NOT NULL DEFAULT 'auto';
ALTER TABLE conversations ADD COLUMN last_language TEXT NOT NULL DEFAULT '';

-- messages (resolved values recorded for audit/UI)
ALTER TABLE messages ADD COLUMN llm_provider_id TEXT;
ALTER TABLE messages ADD COLUMN llm_model TEXT;
ALTER TABLE messages ADD COLUMN voice_route_json TEXT NOT NULL DEFAULT '{}';
```

### `app_settings` Keys (JSON values)

| Key | Shape / values | Default |
|---|---|---|
| `default_llm` | `{"provider_id": str, "model_id": str}` | seeded from V1 env config |
| `language_directive` | `"auto"` or BCP-47 tag (e.g. `"ml-IN"`) | `"auto"` |
| `voice_fallback_mode` | `"language_fallback"` \| `"strict"` | `"language_fallback"` |
| `tts_preferred_engine` | `"auto"` or engine id | `"auto"` |
| `edge_tts_enabled` | bool (explicit privacy consent) | `false` |
| `remote_stt` | `{"enabled": false, "base_url": "", "model": "whisper-1", "timeout_s": 15}` | disabled |
| `stt_remote_rescue` | `{"enabled": false, "min_audio_seconds": 0.25}` | disabled |
| `remote_tts` | `{"enabled": false, "base_url": "", "model": "", "voice_map": {}, "timeout_s": 30}` | disabled |
| `default_voice_id` | existing V1 setting | `"kokoro-af_heart"` |

API keys for remote STT/TTS are stored in `secrets` (`remote_stt`, `remote_tts`), never in `app_settings` JSON. Write-only input fields accept `api_key`; omitted = unchanged, `""` = clear, non-empty = replace.

### Secret Vault

- Encryption: `cryptography.fernet.Fernet` (new dependency `cryptography>=43`).
- Key source: `VOXPILOT_SECRET_KEY` env var (URL-safe base64 32-byte key) if set; otherwise auto-generate `<data_dir>/.voxpilot.key` on first startup with owner-only permissions (`0600` where supported), and log a one-time warning if permissions cannot be enforced.
- `secrets` values are decrypted only inside backend adapters at request time; never logged, never returned in API responses, never placed in error messages.
- Provider `api_key_env` is an alternative to stored keys (headless/Docker deployments): resolve `os.environ[api_key_env]`; `api_key_source` reports `"stored" | "env" | "none"` and `has_api_key` boolean only.
- Existing V1 env LLM settings (`LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, costs) seed a provider with id `env-default` only when `llm_providers` is empty on first V2 startup. After seeding, the SQLite registry is the source of truth; `.env` remains supported as the seed for headless deployments.

---

## 5. LLM Provider & Model Registry

### Provider Adapters

| `kind` | Protocol | Streaming | Tool calls | Model discovery |
|---|---|---|---|---|
| `openai_compatible` | `POST {base}/chat/completions` (`/v1` normalized), `GET {base}/models` | SSE `data:` chunks | OpenAI `tools` / `tool_calls` | `GET /models`; manual entry always allowed |
| `anthropic` | `POST {base}/messages` | Anthropic SSE events | Anthropic `tools` / `tool_use` blocks | provider adapter `list_models()` when supported; manual entry always allowed |

- `base_url` validation: must be `http://` or `https://`; strip trailing slash; normalize `/v1` exactly once; reject credentials in URL. No arbitrary custom headers in V2.
- Both adapters implement `LLMAdapter`:
  - `list_models() -> list[ModelInfo]` (optional; raises typed `ProviderError` on failure)
  - `test_connection() -> TestResult`
  - `stream_chat(selection, messages, tools, on_text_delta, tool_calls_out, usage_out, cancel_event)`
- **Capability learning**: if a model's `supports_tools` is `NULL` (unknown), the orchestrator attempts tools when enabled. If the provider returns a 400-class "tools/function calling unsupported" error before emitting text, retry the turn once without tools, emit `notice` (`level: "warn"`, code `MODEL_TOOLS_UNSUPPORTED`), and persist `supports_tools = 0` on `llm_models`. Other 400 errors are not retried.
- **Streaming usage**: send `stream_options: {"include_usage": true}` only when `supports_stream_usage = 1`; on a 400 mentioning `stream_options`, retry once without it and set `supports_stream_usage = 0`.
- **Buffered fallback**: when `supports_streaming = 0`, perform a non-stream request and emit the full text as one delta; voice chunking still works.
- Upstream errors surface as `LLMUpstreamError` with sanitized message (status + short body snippet; never request headers/key).

### Selection Semantics

- Global default: `app_settings.default_llm` (`provider_id`, `model_id`), validated to reference an enabled provider and enabled model.
- Per-conversation override: `conversations.llm_provider_id` + `llm_model`; both set together, or both `NULL` to inherit default.
- Resolution order: conversation override (if provider/model still enabled) > global default > `env-default` seeded selection. If a conversation references a deleted/disabled provider/model, fall back to global default and emit a `notice` once per session; do not fail silently.
- Switching models does not rewrite message history; subsequent turns use the new selection. Each assistant message records resolved `llm_provider_id`/`llm_model`.
- Cost telemetry uses the selected model's `input_cost_per_1m`/`output_cost_per_1m`. If either is `NULL`, `usage.pricing_known = false` and `llm_cost_usd` is `null` (frontend shows "cost unknown" instead of `$0.00`).

### REST API

All routes require access-token auth (same middleware as `/api/voices`). Structured errors use `{"detail": {"code": "...", "message": "...", "details": ...}}`.

| Method | Path | Body / Query | Response |
|---|---|---|---|
| `GET` | `/api/providers` | — | `{"providers": [ProviderOut]}` (no secrets) |
| `POST` | `/api/providers` | `{name, kind, base_url, api_key?, api_key_env?, supports_model_discovery?}` | `201 ProviderOut` |
| `PATCH` | `/api/providers/{id}` | partial fields; `api_key` omitted/`""`/value | `ProviderOut` |
| `DELETE` | `/api/providers/{id}` | — | `204`; `409 PROVIDER_IN_USE` if global default; conversations referencing it reset to inherit default |
| `POST` | `/api/providers/{id}/test` | — | `{ok, latency_ms, model_count, error?}` |
| `POST` | `/api/providers/{id}/models/refresh` | — | `{"models": [ModelOut]}` |
| `POST` | `/api/providers/{id}/models` | manual `{model_id, display_name?, context_window?, supports_tools?, supports_streaming?, supports_stream_usage?, input_cost_per_1m?, output_cost_per_1m?}` | `201 ModelOut` |
| `PATCH` | `/api/providers/{id}/models/{model_id}` | enable/disable, display/capabilities/pricing overrides | `ModelOut` |
| `GET` | `/api/models` | — | `{"default": Selection, "models": [ModelOut]}` |
| `PUT` | `/api/settings/llm` | `{"provider_id", "model_id"}` | `{"default": Selection}` |
| `PATCH` | `/api/conversations/{id}` | `{title?, voice_id?, llm_provider_id?, llm_model?, language_directive?}` | updated conversation |
| `POST` | `/api/tts` | `{text, voice_id?, language?, rate?, format?}` (`text` 1–4000 chars; `rate` 0.75–1.5; `format: "wav"`) | `audio/wav` mono PCM16 with route headers |

`ProviderOut` example:

```json
{
  "id": "local-ollama",
  "name": "Local Ollama",
  "kind": "openai_compatible",
  "base_url": "http://localhost:11434/v1",
  "api_key_source": "none",
  "has_api_key": false,
  "enabled": true,
  "supports_model_discovery": true,
  "created_at": "2026-12-23T00:00:00Z",
  "updated_at": "2026-12-23T00:00:00Z"
}
```

`ModelOut` adds `provider_id`, `provider_name`, `model_id`, `display_name`, `context_window`, `supports_tools`, `supports_streaming`, `supports_stream_usage`, `input_cost_per_1m`, `output_cost_per_1m`, `source`, `enabled`, `available` (provider enabled + model enabled).

Validation rules:

- `name` 1–80 chars; `kind` in enum; `base_url` valid http(s), max 2048 chars; `model_id` 1–200 chars; `api_key_env` must match `^[A-Z_][A-Z0-9_]*$`.
- `DELETE` provider removes its `llm_models` rows and `secrets` key; `409` if it is the current global default.
- Provider API responses and logs never include key material; request bodies for provider endpoints are excluded from error echo.

### WebSocket Additions

- Client `set_config` accepts optional `llm_provider_id`, `llm_model`, `language_directive` (validated; invalid → `error` `INVALID_CONFIG` without changing session).
- `session_ready` and `config_updated` include `llm_provider_id`, `llm_model` (resolved or `null` for default), `language_directive`.
- Assistant turn records resolved model; `metrics` adds `llm_provider_id`, `llm_model`, `pricing_known`.

---

## 6. Language Pipeline

New module: `backend/app/services/language.py`.

### Tag Normalization

- Canonical internal/API tag is BCP-47 (`en-US`, `ml-IN`, `hi-IN`, `zh-CN`).
- STT ISO-639-1 codes expand through a default-region table: `en→en-US`, `ml→ml-IN`, `hi→hi-IN`, `bn→bn-IN`, `ta→ta-IN`, `te→te-IN`, `kn→kn-IN`, `gu→gu-IN`, `pa→pa-IN`, `or→or-IN`, `mr→mr-IN`, `ur→ur-PK`, `ar→ar-SA`, `he→he-IL`, `fa→fa-IR`, `ru→ru-RU`, `uk→uk-UA`, `de→de-DE`, `fr→fr-FR`, `es→es-ES`, `pt→pt-BR`, `it→it-IT`, `nl→nl-NL`, `pl→pl-PL`, `tr→tr-TR`, `vi→vi-VN`, `th→th-TH`, `id→id-ID`, `ms→ms-MY`, `ja→ja-JP`, `ko→ko-KR`, `zh→zh-CN`, `yue→zh-HK`, `sw→sw-KE`. Unknown/empty → `und`.
- Language matching helper `language_matches(engine_tag, target_tag)`: exact match or same primary subtag (`ml` matches `ml-IN`); wildcard `*` matches all.

### Script Detection (Typed Turns)

`detect_script_hint(text) -> ScriptHint {script, language_tag | None, confidence}`:

| Script | Unicode block(s) | Hint |
|---|---|---|
| Malayalam | U+0D00–U+0D7F | `ml-IN` |
| Devanagari | U+0900–U+097F | `hi-IN` (Marathi/Nepali need directive) |
| Bengali | U+0980–U+09FF | `bn-IN` |
| Gurmukhi | U+0A00–U+0A7F | `pa-IN` |
| Gujarati | U+0A80–U+0AFF | `gu-IN` |
| Odia | U+0B00–U+0B7F | `or-IN` |
| Tamil | U+0B80–U+0BFF | `ta-IN` |
| Telugu | U+0C00–U+0C7F | `te-IN` |
| Kannada | U+0C80–U+0CFF | `kn-IN` |
| Sinhala | U+0D80–U+0DFF | `si-LK` |
| Thai | U+0E00–U+0E7F | `th-TH` |
| Arabic | U+0600–U+06FF | `ar-SA` |
| Hebrew | U+0590–U+05FF | `he-IL` |
| Cyrillic | U+0400–U+04FF | `ru-RU` (Ukrainian etc. need directive) |
| Greek | U+0370–U+03FF | `el-GR` |
| Hangul | U+AC00–U+D7AF, U+1100–U+11FF | `ko-KR` |
| Kana | U+3040–U+30FF | `ja-JP` |
| Han (no Kana) | U+4E00–U+9FFF | `zh-CN` (Japanese kanji-only needs directive) |
| Latin / none | — | `und` |

- Mixed scripts: count letters per script; ignore Latin when any non-Latin script is present unless Latin count is strictly larger; ties → `und`. Punctuation/digits/emoji are ignored.
- Latin-script typed turns are intentionally not language-guessed; they use explicit `language_directive`, else conversation `last_language`, else `en-US`. The UI language pill makes this explicit.

### Resolution Algorithm

```python
@dataclass(frozen=True)
class LanguageResolution:
    tag: str                 # canonical BCP-47, never empty; 'und' allowed only before default
    source: Literal["directive", "stt", "script", "conversation", "default"]
```

- **Voice turn**: explicit directive > STT language (if `language_probability >= 0.5` and not `und`/empty) > conversation `last_language` > default `en-US`.
- **Typed turn**: explicit directive > script hint (if non-`und`) > conversation `last_language` > default `en-US`.
- Explicit directive values: `"auto"` or a normalized BCP-47 tag validated against a UI-provided list plus free-entry; invalid tags rejected at API boundary (`422 INVALID_LANGUAGE_TAG`).
- Persist resolved `tag` on user/assistant `messages.language` and `conversations.last_language`.

### Prompt Directive

- Orchestrator receives resolved tag + source. System prompt includes:
  - explicit/auto resolved target: `"Reply in {language_name} ({tag}). Keep spoken phrasing natural for that language."`
  - when the user explicitly asks to switch language in-message and directive is `auto`: `"If the user explicitly asks for another language, follow the user's request."`
- `transcript` WS event carries BCP-47 `language` and `language_source` (`stt|directive|script|conversation|default`).
- `assistant_done` carries resolved `language`.

### Examples

| Voice selected | Turn | Directive | Resolved | Behavior |
|---|---|---|---|---|
| Malayalam clone (`ml-IN`) | Typed English | `auto` | `en-US` (conversation/default) | Cross-lingual clone if engine supports `en-US`; else language fallback with notice |
| Malayalam clone | Voice Malayalam | `auto` | `ml-IN` (STT) | Clone if engine supports `ml-IN`; else fallback |
| Any | Typed Malayalam | `auto` | `ml-IN` (script) | Clone/preset routed for Malayalam |
| English preset | Typed Malayalam | `auto` | `ml-IN` (script) | Preset language mismatch → language-matched preset/Edge fallback + notice |
| Any | Typed Latin (Spanish) | `es-ES` | `es-ES` (directive) | LLM prompt + TTS target Spanish |

---

## 7. Speech Recognition (STT) Registry

### Engines

| Engine id | Kind | Languages | Availability |
|---|---|---|---|
| `faster-whisper` | local | Whisper multilingual set (`*` with model support) | `faster-whisper` installed + model cached/downloadable by runtime |
| `remote-openai-stt` | remote OpenAI-compatible `/audio/transcriptions` | configured model's languages (treat as `*`) | `remote_stt.enabled` + `base_url` + model + reachable |

- Local `STTService` keeps V1 behavior (in-memory WAV, `beam_size=1`, retry on low logprob, idle unload, `Transcript` fields).
- Remote rescue request: `POST {base}/audio/transcriptions` (normalize `/v1` once) multipart `file=utterance.wav` (16 kHz mono PCM16 WAV), `model=remote_stt.model`, optional `language=<primary subtag>` only when an explicit directive exists; `Authorization: Bearer <key>` only if configured. Timeout `remote_stt.timeout_s` (default 15 s). Accept JSON `{"text": "...", "language"?: "..."}` or `text/plain`; response text capped at 8000 chars. Audio > 25 MB rejected locally.
- **Trigger policy** (`stt_remote_rescue.enabled = true` only):
  1. Local `STTUnavailableError` → try remote.
  2. Local transcript `is_empty` or `is_uncertain`, and utterance duration `>= stt_remote_rescue.min_audio_seconds` (default 0.25 s) → try remote.
  3. Local confident non-empty transcript → never call remote.
- **Failure policy**: if remote fails/timeouts, emit `notice` (`code: STT_REMOTE_RESCUE_FAILED`, `level: "warn"`), keep local transcript when non-empty; if local was unavailable and remote failed → error `STT_UNAVAILABLE`. Never silently discard speech.
- **Privacy**: disabled by default; Settings UI shows disclosure "Audio from uncertain turns is sent to the configured STT endpoint"; metrics record `stt_engine` (`faster-whisper` | `remote-openai-stt`) and `stt_remote_rescue` boolean. Keys in `secrets["remote_stt"]`.
- **Cancellation**: rescue uses `asyncio` with timeout and is cancelled on barge-in/turn cancellation; no stale transcript may start a turn after interrupt.
- Settings API: `PATCH /api/settings` accepts `remote_stt` object (with optional write-only `api_key`) and `stt_remote_rescue`; `GET /api/settings` redacts key (`has_remote_stt_key`).
- `GET /api/system/info` reports `stt_remote_rescue_enabled`.

---

## 8. Speech Synthesis (TTS) Registry & Routing

### Engine Capability Catalog

Capabilities are declared by the curated catalog (code/JSON) and exposed via `GET /api/engines`. `languages` lists target languages the engine can synthesize; `cross_lingual` means it can speak a supported target language using a reference voice from another language.

| Engine id | Kind | Clone | Network | Languages (declared by catalog) | Tier / Notes |
|---|---|---|---|---|---|
| `kokoro` | local | no | no | `en-US`, `en-GB`, `es`, `fr`, `hi`, `it`, `ja`, `pt-BR`, `zh-CN` (9 locales / 8 languages, 54 voices) | Tier 2+; CPU/GPU; Apache-2.0; 82M params, ~310 MB |
| `piper` | local | no | no | per-voice locales from catalog; includes Malayalam `ml_IN` preset (`arjun` medium) | Tier 1+; CPU; ~60 MB/voice; Python runtime GPL-3.0-or-later / per-voice terms; no cloning |
| `pocket-tts` | local | gated | no | `en`, `fr`, `de`, `pt`, `it`, `es` | Tier 2+; CPU; 100M params, ~219 MB/language; non-gated weights are preset-only; cloning requires gated `kyutai/pocket-tts` weights + HF auth; ~6x realtime CPU |
| `pocket-tts-multilingual` | local | yes | no | 7 languages: `en-US`, `hi-IN`, `mr-IN`, `kn-IN`, `ta-IN`, `te-IN`, `ml-IN` | Tier 2+; CPU streaming; community 6-layer Pocket TTS finetune, ~418 MiB weights, CC-BY-4.0 weights; cross-lingual clone; lowest default Malayalam clone priority after IndicF5/OmniVoice; Malayalam quality weaker than high-resource languages |
| `chatterbox-nano` | local | yes | no | `en` | Tier 2+; CPU; 110M params, MIT; ~3x realtime on 8 CPU cores; English only |
| `chatterbox-turbo` | local | yes | no | `en` | Tier 3; 350M params, ~1.8–4 GB weights, 4 GB VRAM; MIT; English only; low-latency voice agents |
| `chatterbox-multilingual` | local | yes | no | 23 languages: `ar`, `da`, `de`, `el`, `en`, `es`, `fi`, `fr`, `he`, `hi`, `it`, `ja`, `ko`, `ms`, `nl`, `no`, `pl`, `pt`, `ru`, `sv`, `sw`, `tr`, `zh` (no Malayalam/Tamil/Telugu/Kannada) | Tier 3; 500M params, ~2 GB weights, 4 GB VRAM; MIT; upstream archived Aug 2026 (no longer maintained) |
| `qwen3-tts` | local | yes | no | `zh`, `en`, `ja`, `ko`, `de`, `fr`, `ru`, `pt`, `es`, `it` only (no Malayalam/Hindi/Arabic) | Tier 3 (`0.6B-Base`, 2.5 GB total incl. tokenizer, ~3–4 GB VRAM) / Tier 4 (`1.7B-Base`, 4.5 GB, ~6 GB VRAM); Apache-2.0; 97 ms streaming; cross-lingual within its 10 languages |
| `indicf5` | local | yes | no | 11 Indian languages: `as`, `bn`, `gu`, `hi`, `kn`, `ml`, `mr`, `or`, `pa`, `ta`, `te` | Tier 3; 351M params, ~1.4 GB weights; MIT; gated HF terms; GPU recommended (CPU slow); prompt-based zero-shot clone from reference audio + transcript |
| `omnivoice` | local | yes | no | 600+ languages (catalog list; includes `ml`, `hi`, `ar`, `ta`, `te`, `bn`, etc.) | Tier 3/4; 3.3 GB total (2.45 GB model + 0.8 GB tokenizer), ~4 GB VRAM; fast on GPU (RTF as low as 0.025), slow on CPU; Apache-2.0 code, **CC-BY-NC weights** (restricted, explicit ack) |
| `edge-tts` | remote | **no** | yes | ~130 locales from bundled voice catalog (includes `ml-IN`) | Disabled by default; no key; preset/fallback only |
| `openai-compatible-tts` | remote | **no** | yes | configured `voice_map` locales | Disabled by default; key server-side; preset/fallback only |

**Engine evaluation notes (Dec 2026):**

- **Qwen3-TTS is useful but not a Malayalam/Hindi/Arabic engine.** Its 0.6B Base checkpoint is the best permissive (Apache-2.0) lightweight clone engine for its 10 languages (Chinese, English, Japanese, Korean, German, French, Russian, Portuguese, Spanish, Italian): 2.5 GB total download, ~3–4 GB VRAM, 97 ms streaming, 3-second clone. It must never be advertised for Malayalam or other unsupported languages; router language matching prevents that.
- **IndicF5 is the better permissive option for Malayalam and Indic cloning.** 351M params, 1.4 GB weights, MIT license, 11 Indian languages including Malayalam, Hindi, Bengali, Tamil, Telugu, Kannada, Gujarati, Marathi, Odia, Punjabi, Assamese. Gated HF terms require manual acceptance; GPU recommended. Quality/speed still need a benchmark against OmniVoice before claiming parity.
- **OmniVoice is the broadest multilingual clone engine, but restricted.** 600+ languages, 3.3 GB download, ~4 GB VRAM, very fast on GPU, voice cloning + voice design. Model weights are CC-BY-NC (non-commercial); code is Apache-2.0. Keep it opt-in with explicit restricted-license acknowledgment; never bundle weights or make it the only Malayalam clone path. For imported references longer than 10 s, the adapter derives a sentence-aligned 3-10 s conditioning slice (only when transcript sentences match long internal pauses 1:1, without modifying the stored profile or reference WAV) because upstream recommends 3-10 s prompts and long references slow every iterative decoding step.
- **Chatterbox-Nano is the lightweight CPU clone option for English only.** 110M params, MIT, ~3x realtime on 8 CPU cores. Not useful for Malayalam/Hindi/Arabic; good for Tier 2 English voice agents.
- **Chatterbox Multilingual covers Hindi/Arabic/Malay (23 languages) with MIT weights and 4 GB VRAM, but no Malayalam and upstream is archived (Aug 2026).** Keep as an opt-in engine with a maintenance warning; prefer IndicF5 for Indic languages and Qwen3-TTS for its 10 languages.
- **Pocket TTS is the CPU-first multilingual preset/clone engine for 6 European languages** (en, fr, de, pt, it, es); non-gated weights are preset-only, cloning requires gated weights + HF auth. Not useful for Malayalam.
- **Pocket TTS Multilingual is the CPU streaming clone option for Malayalam/Indic.** Community 6-layer Pocket TTS finetune (`Thanushttk/pocket-tts-multilingual`, pinned commit), ~418 MiB non-gated CC-BY-4.0 weights, 7 languages (`en-US`, `hi-IN`, `mr-IN`, `kn-IN`, `ta-IN`, `te-IN`, `ml-IN`), uses the `pocket-tts` runtime. Warm CPU first chunk is ~0.2–0.3 s and realtime factor ~0.75–0.8 on a Ryzen 5 4600H; cold first use loads the model + encodes the voice (~17 s). Malayalam is the weakest upstream language (model card WER ~23.7%), so keep it opt-in and below IndicF5/OmniVoice in default clone priority.
- **Piper provides the local Malayalam preset fallback** (`ml_IN-arjun-medium`, ~60 MB) for Tier 1 machines and when no clone engine is installed; it cannot clone.
- **Evaluated and deferred:** Supertonic 3 (99M ONNX, 31 languages, OpenRAIL-M weights, no Malayalam, no cloning; useful Tier 1 preset engine later), VoxCPM2 (Apache-2.0 but 8 GB VRAM and heavy), F5-TTS v1 (CC-BY-NC), KittenTTS 2 (restricted, English), VoxForge Edge+DSP morph (approximation, not V2 core).
- `piper-tts` is accepted as a catalog alias for `piper` (VoxForge naming compatibility).
- `VoiceProfileOut.compatible_engines` is computed from this catalog: for cloned profiles, cloning engines that support the profile's target languages/cross-lingual; for presets, engines that can speak that preset.
- Add additive fields to `VoiceProfileOut`: `available_engines: list[str]` (installed/ready engines compatible with the voice) and `fallback_only: bool` (`source == "voxpersona"` and no available cloning engine). UI badges use these.
- Existing V1 preset IDs stay stable. Edge voices are exposed only when `edge_tts_enabled` is true as virtual presets: `id: "edge:<ShortName>"`, `source: "preset"`, `engine_id: "edge-tts"`, `language: <locale>`, `gender`, `description`, `compatible_engines: ["edge-tts"]`, `ready: true`. Catalog is a bundled JSON snapshot (derived from VoxForge's locale table, no runtime network needed to list).

### Edge TTS Capability Boundary (Important)

- Edge TTS provides natural **preset** neural voices across ~130 locales, free, without an API key. It **cannot clone a voice**.
- VoxForge's Edge + DSP morph path is an approximation with lower identity fidelity than neural zero-shot cloning. VoxPilot V2 therefore sets `supports_cloning = false` for `edge-tts` and never passes `.voxpersona` reference audio to it.
- Cloned profiles only use neural cloning engines (`indicf5`, `qwen3-tts`, `omnivoice`, `chatterbox-*`, `pocket-tts`, `pocket-tts-multilingual`) when compatible and installed. If none is available, VoxPilot falls back to a locale/gender-matched preset (Piper for Malayalam, Kokoro for Hindi/European, Edge TTS if enabled, otherwise remote TTS) and clearly labels the turn as a fallback. Users who require exact clone identity set `voice_fallback_mode = "strict"` and install a compatible cloning engine.

### Recommended Engine Stack by Tier

| Tier | Preset engines (local) | Clone engines | Optional remote fallback |
|---|---|---|---|
| Tier 1 Minimal | Piper (incl. `ml_IN-arjun-medium`) | none (CPU clone not recommended) | Edge TTS (opt-in), remote TTS |
| Tier 2 Standard | Piper, Kokoro, Pocket TTS presets | Pocket TTS (6 European languages, gated), Chatterbox-Nano (English, CPU) | Edge TTS (opt-in), remote TTS |
| Tier 3 Pro (4 GB VRAM) | Piper, Kokoro, Pocket TTS | Qwen3-TTS 0.6B Base (10 languages), IndicF5 (11 Indic languages incl. Malayalam, gated), Chatterbox Multilingual (23 languages, archived), Chatterbox Turbo (English low latency) | Edge TTS (opt-in), remote TTS |
| Tier 4 Enterprise (8 GB+ VRAM) | Piper, Kokoro, Pocket TTS | Tier 3 engines + Qwen3-TTS 1.7B Base (best quality 10 languages), OmniVoice (600+ languages, CC-BY-NC restricted opt-in) | Edge TTS (opt-in), remote TTS |

**Catalog priority order for clone routing** (when user did not pick `tts_preferred_engine`): permissive local engines first, then restricted opt-in engines: e.g. for `ml-IN`: `indicf5` > `omnivoice`; for `hi-IN`: `indicf5` > `chatterbox-multilingual` > `omnivoice`; for `en-US`: `chatterbox-nano` (Tier 2 CPU) / `qwen3-tts` (Tier 3) > `chatterbox-turbo` > `omnivoice`; for `ar-SA`: `chatterbox-multilingual` > `omnivoice`; for `zh-CN`/`ja-JP`/`ko-KR`/`de-DE`/`fr-FR`/`ru-RU`/`pt-BR`/`es-ES`/`it-IT`: `qwen3-tts` > `omnivoice`. OmniVoice is selected by default only when no permissive compatible engine exists or when the user explicitly prefers it and accepts its restricted-license notice.

### Routing Algorithm (`TTSEngineRouter.resolve`)

Inputs: `voice_id`, optional `VoiceProfileRecord`, `target_language` (BCP-47), hardware profile, engine registry (availability), settings (`tts_preferred_engine`, `voice_fallback_mode`, `edge_tts_enabled`, remote TTS config).

Output:

```python
@dataclass(frozen=True)
class TTSResolution:
    requested_voice_id: str
    resolved_voice_id: str
    engine_id: str
    mode: Literal["clone", "preset", "fallback"]
    language: str
    fallback_reason: str | None   # e.g. no_clone_engine_installed, no_clone_engine_for_language,
                                  # preset_engine_unavailable, preset_language_mismatch, edge_disabled
    uses_network: bool
    notice: str | None
```

1. **Resolve requested voice**: built-in preset, Edge virtual preset, remote preset, or imported `.voxpersona` profile.
2. **Cloned profile (`source == "voxpersona"`)**:
   - Candidate clone engines = available engines with `supports_cloning = true` and `target_language` in engine's supported target languages (or wildcard). A candidate supports cross-lingual if `cross_lingual = true` and target language differs from profile language; candidate must still declare target language support.
   - Order: user `tts_preferred_engine` if valid > catalog priority for hardware tier > exact profile-language match > cross-lingual. Use speaker cache / reference audio + transcript; pass `language=target_language` to engine.
   - If candidate exists → `mode = "clone"`.
   - Else if `voice_fallback_mode == "strict"` → raise `VoiceFallbackBlockedError` (`VOICE_FALLBACK_BLOCKED`; preview HTTP 503 JSON).
   - Else **language fallback**:
     - Select best available preset for `target_language`: (a) local preset with matching language/base language, gender match preferred; (b) Edge virtual preset matching locale and gender preference (only if `edge_tts_enabled`); (c) configured remote TTS voice mapping; (d) any available preset supporting target language.
     - Found → `mode = "fallback"`, `resolved_voice_id = <preset id>`, `fallback_reason = "no_clone_engine_installed"` if no cloning engine is available at all, else `"no_clone_engine_for_language"`, with human-readable `notice`.
     - Not found → raise `TTSEngineUnavailableError` (`TTS_UNAVAILABLE`); text remains in chat, UI gets notice.
3. **Preset voice**:
   - Bound engine (`voice.engine_id`) available and voice language matches target language (base match) → `mode = "preset"`.
   - If bound engine unavailable → try same-language fallback (reason `preset_engine_unavailable`) unless strict → `VOICE_FALLBACK_BLOCKED`.
   - If voice language does not match target language → language fallback to a target-language preset (reason `preset_language_mismatch`) unless strict. (A language-bound preset never reads another language's text.)
4. **No silent fallback**: router logs resolution, gateway emits `voice_route` once per turn before the first audio frame, and preview responses expose route headers.

### `voice_route` WebSocket Event

```json
{
  "type": "voice_route",
  "turn_id": 3,
  "requested_voice_id": "vp_voxforge_ml_01",
  "resolved_voice_id": "edge:ml-IN-SobhanaNeural",
  "engine_id": "edge-tts",
  "mode": "fallback",
  "language": "ml-IN",
  "fallback_reason": "no_clone_engine_for_language",
  "uses_network": true,
  "notice": "Cloned voice 'Anjali Warm' has no compatible clone engine for ml-IN; using Malayalam preset voice."
}
```

- `mode = "clone" | "preset"` has `fallback_reason: null`, `notice: null`.
- Emitted before first binary audio frame for the turn; also stored in `messages.voice_route_json` for assistant messages.
- `metrics` adds `tts_engine`, `voice_mode`, `voice_fallback_reason`, `tts_uses_network`.

### Preview Endpoint

`GET /api/voices/{id}/preview?rate=1.0&language=<tag>`:

- Uses the same router resolution with `language` defaulting to the voice's language (presets) or conversation/default language; caches by `(voice_id, version_tag, rate, language, resolution.engine_id, resolution.resolved_voice_id)`.
- Response headers: `X-VoxPilot-Engine`, `X-VoxPilot-Voice-Mode`, `X-VoxPilot-Fallback-Reason` (when fallback), `X-VoxPilot-Language`.
- Strict block → `503` JSON `{"code": "VOICE_FALLBACK_BLOCKED", "message": "..."}`.
- Preview sample text uses the target language when known (a small per-language greeting table, fallback to voice name + neutral phrase).

### Arbitrary-Text TTS Endpoint (`POST /api/tts`)

```json
{
  "text": "നമസ്കാരം, ഇത് ഒരു നറേഷൻ ആണ്.",
  "voice_id": "qwen3-cloned-...",
  "language": "ml-IN",
  "rate": 1.0,
  "format": "wav"
}
```

- `voice_id` defaults to the runtime default voice; `language` defaults to the voice's language; `rate` is bounded `0.75–1.5`; `text` is trimmed and capped at 4000 characters; only mono 16-bit PCM WAV is returned (`format: "mp3"` is rejected `422`). Unknown body fields are rejected.
- Uses the shared voice lookup and router resolution from the preview endpoint, so clone routing, strict-mode blocking (`503 VOICE_FALLBACK_BLOCKED`), fallback disclosure, and Edge/remote consent toggles apply identically. Cloned reference audio is passed only to local clone engines; preset/remote fallback receives text only.
- Response is `audio/wav` with `Cache-Control: no-store` (arbitrary text is not cached). Headers: `X-VoxPilot-Requested-Voice`, `X-VoxPilot-Resolved-Voice`, `X-VoxPilot-Engine`, `X-VoxPilot-Voice-Mode`, `X-VoxPilot-Language`, `X-VoxPilot-Uses-Network`, `X-VoxPilot-Audio-Seconds`, and `X-VoxPilot-Fallback-Reason` when fallback occurred. `Content-Disposition: inline; filename="voxpilot-tts.wav"`.
- Error responses use structured `{"detail": {"code", "message"}}`: `404 VOICE_NOT_FOUND`, `503 VOICE_FALLBACK_BLOCKED`, `503 TTS_UNAVAILABLE`, `503 TTS_SYNTHESIS_FAILED`, `503 TTS_EMPTY_AUDIO`, `422` validation errors.
- Local engine synthesis is serialized per engine in the router so concurrent WS turns and `/api/tts` calls cannot race model weights or exhaust VRAM on 4 GB GPUs.

### Engine Adapter Contract

```python
class TTSEngine(ABC):
    engine_id: str
    capabilities: TTSCapabilities

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def synthesize_stream(
        self,
        text: str,
        *,
        voice_id: str,
        profile: VoiceProfileRecord | None = None,
        rate: float = 1.0,
        language: str | None = None,
    ) -> AsyncIterator[AudioChunk]: ...
```

- `AudioChunk.pcm16` remains mono 16-bit PCM at `sample_rate` (24 kHz target); WS binary framing unchanged.
- All adapters keep V1 error semantics: missing package/weights → `TTSEngineUnavailableError`; runtime failures logged and surfaced as `notice`/`error`, never swallowed.
- **Edge TTS adapter** (`backend/app/services/tts/edge_tts.py`, extra `[edge]` = `edge-tts`, `soundfile`):
  - Optional dependency; if missing, engine reports unavailable with install hint.
  - Uses bundled catalog for voice ShortNames; synthesizes per text chunk with timeout (15 s), decodes MP3 to mono float/PCM16 via `soundfile` (or explicit decode error if unsupported), resamples to 24 kHz, yields `AudioChunk`.
  - Cross-script text: reuse VoxForge-style segmentation only where needed (e.g. Malayalam voice with Latin spans → matching gender English-Indian Edge voice), so mixed-language replies do not produce silent/garbled audio. Keep this logic in the Edge adapter, not the router.
  - Network errors → typed `TTSEngineUnavailableError`/`TTSEngineError`; router may try next fallback candidate if available, emits notice.
- **OpenAI-compatible TTS adapter** (`openai_compatible_tts.py`):
  - `POST {base}/audio/speech` with `{model, input, voice, response_format: "wav", speed}`; `voice` chosen from `remote_tts.voice_map` by target language or `"default"`; API key from `secrets["remote_tts"]`.
  - Decode WAV/MP3 response to PCM16 24 kHz; `supports_cloning = false`; only preset/fallback.
- **OmniVoice adapter** (`omnivoice.py`): add missing V1 engine adapter (optional `[cloning]`/sidecar HTTP mode) so `compatible_clone_engines` never advertises an unimplemented engine; catalog marks it restricted (CC-BY-NC weights acknowledgment) and opt-in.

---

## 9. Engine Catalog, Hardware Tiers & Weight Installer

### Four-Tier Hardware Profile (Mirrors VoxForge)

`HardwareTier = Literal["tier_1_minimal", "tier_2_standard", "tier_3_pro", "tier_4_enterprise"]`

Classification order (deterministic, based on real probes only; no fabricated accelerators):

| Tier | Criteria (first match wins) | VoxForge recommended engines | VoxPilot default placement |
|---|---|---|---|
| `tier_4_enterprise` | CUDA/MPS GPU with VRAM >= 8192 MB **and** RAM >= 16384 MB | `qwen3-tts`, `kokoro`, `piper`, `edge-tts` | STT `large-v3-turbo` float16 CUDA; TTS GPU; cross-lingual clone default |
| `tier_3_pro` | (CUDA/MPS GPU with VRAM >= 4096 MB) **or** RAM >= 12288 MB | `kokoro`, `piper`, `pocket-tts`, `edge-tts` | STT `small` int8 CPU (preserve VRAM for TTS); TTS GPU/CPU; opt-in `chatterbox-*` (4 GB) |
| `tier_2_standard` | AVX2 or NEON SIMD, **or** RAM >= 6144 MB | `piper`, `pocket-tts`, `kokoro`, `edge-tts` | STT `small` int8 CPU; TTS CPU; clone `pocket-tts` (English) |
| `tier_1_minimal` | otherwise | `piper`, `edge-tts` | STT `base`/`tiny` int8 CPU; TTS CPU; no local clone engine recommended (fallback or remote) |

- Probe additions: `simd: {avx, avx2, avx512, neon}` (Linux `/proc/cpuinfo`, macOS `sysctl`/arch, Windows `IsProcessorFeaturePresent(PF_AVX2_INSTRUCTIONS_AVAILABLE)` via ctypes), `accelerators: [{kind: "cuda"|"mps", name, vram_mb}]`, `tier_label`.
- Keep `HardwareProfile` fields used by UI (`tier`, `cpu_cores`, `ram_mb`, `cuda_available`, `mps_available`, `vram_mb`, `gpu_name`, `stt_device`, `stt_model`, `tts_device`, `recommended_clone_tts`, `recommended_preset_tts`, `speech_cost_per_min_usd`, `installed_engines`) and add `tier_label`, `simd`, `recommended_tts_engines`.
- `tier_1_cpu` / `tier_2_entry_gpu` / `tier_3_pro_gpu` V1 values are removed in V2; frontend types, tests, and docs update together. `recommended_clone_tts` becomes `null` on Tier 1 and the best available/catalog clone engine on other tiers.
- Engine catalog declares `min_tier` and `min_vram_mb`; hardware tier drives recommendations/defaults, while users may explicitly install an engine that fits their hardware even if not in the default list.

### Engine Catalog Manifest

`backend/app/data/engines.json` (validated by Pydantic at startup; tests cover schema):

```json
{
  "id": "qwen3-tts",
  "display_name": "Qwen3-TTS",
  "kind": "local",
  "supports_cloning": true,
  "cross_lingual": true,
  "supports_streaming": true,
  "requires_network": false,
  "languages": ["en-US", "zh-CN", "ja-JP", "..."],
  "min_tier": "tier_3_pro",
  "min_vram_mb": 4096,
  "python_extra": "cloning",
  "python_module": "qwen_tts",
  "license": "Apache-2.0 (weights); sidecar licenses vary",
  "restricted": false,
  "requires_ack": false,
  "weights": [
    {"id": "qwen3-tts-0.6b", "url": "https://...", "sha256": "<64 hex>", "size_mb": 1800, "dest": "qwen3-tts", "gated": false}
  ],
  "manual_install_reason": null
}
```

- `weights` URLs must be HTTPS and allowlisted in the catalog; `sha256` is required for every downloadable artifact. Gated weights (e.g. Pocket TTS cloning weights) set `gated: true` + `manual_install_reason`; V2 installer does not download them and UI shows manual instructions.
- Restricted/non-commercial weights (e.g. OmniVoice CC-BY-NC) set `restricted: true`, `requires_ack: true`; installation requires explicit `accept_restricted_license: true` in the request; UI shows license text before enabling install.
- Catalog declares language lists per engine (exact source of truth for routing); tests assert every engine referenced by `compatible_engines` exists in the catalog.

### Engine API

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/engines` | `{hardware_tier, engines: [EngineOut]}`; `EngineOut` includes catalog metadata + runtime state (`ready`, `missing_package`, `weights_missing`, `remote_disabled`, `not_supported`), `python_package_installed`, `weights_installed`, `compatible_with_hardware`, `install_supported`, `manual_install_reason` |
| `POST` | `/api/engines/{id}/install` | body `{accept_restricted_license?: bool}`; `202 {job_id}`; `409 ENGINE_ALREADY_INSTALLED` / `ENGINE_JOB_ACTIVE` / `HARDWARE_UNSUPPORTED`; `422 RESTRICTED_LICENSE_NOT_ACCEPTED` |
| `GET` | `/api/engines/jobs/{job_id}` | job status/progress/error |
| `POST` | `/api/engines/jobs/{job_id}/cancel` | request cooperative cancel; job ends `cancelled` |

Install job flow: validate engine + hardware + license ack → check disk space (`size_mb` + 10% headroom) → create job `queued` → stream HTTPS download to temp file under `data/models/.tmp/` with progress updates (`downloading`) → verify SHA-256 (`verifying`; mismatch deletes temp and fails with `CHECKSUM_MISMATCH`) → atomic move to `data/models/<engine>/` (`installing`) → `ready`. Cancel removes temp/partial files. No `pip install`, no shell commands, no arbitrary URLs from request body. Python package absence yields `missing_package` with the exact `pip install -e ".[extra]"` hint; installer manages weights only.

---

## 10. Frontend V2 (React 19 + Redux Toolkit + RTK Query)

State rule: server state lives in RTK Query; UI-only state (open modals, draft forms, selected tab) lives in typed Redux slices. No other state library.

### Top Bar

- **Model picker**: chip shows `provider_name · model_display_name`; opens searchable popover grouped by provider; disabled providers/models show reason; selecting updates active conversation (`PATCH /api/conversations/{id}` or WS `set_config`) and invalidates `Conversation` + `Model` tags. Footer link opens Settings → Models. Shows `Tools` capability badge when known; selecting a tool-less model with web search enabled shows an inline warning.
- **Language pill**: shows `Auto` or current language name/tag; opens a compact selector (Auto + common languages + free-entry BCP-47) and updates conversation `language_directive`.
- **Voice picker** (existing) continues to open Voice Library; active voice button also shows a small fallback indicator if last turn fell back.

### Settings Modal Tabs

1. **General**: appearance, speaking pace, server access token, diagnostics summary.
2. **Models**: default model picker; provider list with add/edit/test/delete; provider form (`name`, `kind`, `base_url`, optional API key write-only placeholder "•••• stored", optional env var name); model list with enable/disable, manual add, refresh discovery, capability/pricing overrides; errors shown inline.
3. **Speech & Language**: language directive default; voice fallback mode (`Language fallback` / `Strict — never substitute voice`); STT local model info; remote STT endpoint + rescue toggle + privacy disclosure; preferred TTS engine; Edge TTS toggle + privacy/quality disclosure (preset only, no cloning); remote TTS endpoint/voice map; test buttons where applicable.
4. **Engines**: hardware tier card (`Tier 3 Pro`, SIMD/VRAM, recommended engines); engine cards with capability badges (Clone/Preset, languages, network, tier, size, license); install button opens consent dialog (restricted license ack when required; manual instructions for gated weights); progress bar + cancel via RTK Query polling while job active; package-missing hint shows install command.
5. **Diagnostics**: existing hardware/telemetry plus resolved model, last `voice_route`, STT engine/rescue flag.

### Voice Library

- Groups: **Cloned Voices** (badge `Clone ready` or `Fallback only`, language tag, description, preview/delete), **Built-in Local Presets**, **Edge Voices** (only when enabled, grouped/filterable by locale), **Remote Presets** (when enabled).
- **Text to Speech Studio** inside Voice Library: textarea (max 4000 chars), synthesis language (voice language or BCP-47), rate `0.75x–1.5x`, Generate button, inline Play/Pause, WAV download, and visible route metadata (clone/preset/fallback, engine, language, duration, on-device vs network, fallback reason warning).
- Preview and Studio use `language` (current language pill/directive or voice language); reads route headers and displays a non-blocking notice when fallback audio was generated.
- Import flow unchanged (`.voxpersona` canonical/legacy); import errors show structured message.

### Chat & Voice Mode

- On `voice_route` with `mode === "fallback"`: show dismissible inline banner/toast with `notice`, language, requested/resolved voice, and fallback reason; attach a small badge to the assistant message/turn. In Voice Mode, show the notice near captions.
- On `notice` (`MODEL_TOOLS_UNSUPPORTED`, `STT_REMOTE_RESCUE_FAILED`, TTS degraded, provider/model reset): show visible warning; never swallow.
- Captions/transcript show resolved language tag; metrics panel shows model/provider, `pricing_known` (unknown cost shown as "cost unknown"), STT engine/rescue, TTS engine/mode.

### RTK Query Endpoints (new/changed)

- Tags: `Provider`, `Model`, `Engine`, `EngineJob`, `Settings`, `Conversation`, `Voice`, `System`.
- Queries/mutations: `getProviders`, `createProvider`, `updateProvider`, `deleteProvider`, `testProvider`, `refreshProviderModels`, `addManualModel`, `updateModel`, `getModels`, `setDefaultModel`, `getSettings`, `updateSettings`, `getEngines`, `installEngine`, `getEngineJob` (polling interval 1000 ms while active), `cancelEngineJob`, `updateConversation` (PATCH), `synthesizeSpeech` (`POST /api/tts` blob + route headers), existing voice/conversation/system endpoints.
- Update `frontend/src/types/voxpilot.ts` and `frontend/src/app/api.ts` together; keep strict TypeScript.

---

## 11. Error Codes & Events Summary

| Code / event | Surface | Meaning |
|---|---|---|
| `PROVIDER_IN_USE` | HTTP 409 | Cannot delete provider that is the global default |
| `PROVIDER_TEST_FAILED` | HTTP 200 `{ok:false,error}` or 502 | Test connection failed; message sanitized |
| `INVALID_LANGUAGE_TAG` | HTTP 422 / WS `error` | Directive not `auto` or valid BCP-47 |
| `INVALID_CONFIG` | WS `error` | Bad `set_config` model/provider/language |
| `MODEL_TOOLS_UNSUPPORTED` | WS `notice` | Model lacks tool calling; turn retried without tools |
| `VOICE_FALLBACK_BLOCKED` | WS `error` / preview 503 | Strict mode and no compatible engine for requested voice/language |
| `TTS_UNAVAILABLE` | WS `notice` / `error`, HTTP 503 | No TTS engine can speak the turn; text still shown |
| `TTS_SYNTHESIS_FAILED` / `TTS_EMPTY_AUDIO` | WS `notice`, `/api/tts` 503 | Engine raised at synthesis time or returned zero audio |
| `VOICE_NOT_FOUND` | `/api/tts` 404 | Requested voice id is unknown or its provider is disabled |
| `STT_REMOTE_RESCUE_FAILED` | WS `notice` | Remote rescue failed; local result kept when available |
| `STT_UNAVAILABLE` | WS `error` | Local STT unavailable and remote rescue off/failed |
| `ENGINE_ALREADY_INSTALLED`, `ENGINE_JOB_ACTIVE`, `HARDWARE_UNSUPPORTED`, `RESTRICTED_LICENSE_NOT_ACCEPTED`, `CHECKSUM_MISMATCH`, `DISK_SPACE_INSUFFICIENT` | HTTP / job error | Installer validation/failure |
| `voice_route` | WS event | Resolved TTS engine/voice/mode/language/fallback reason before first audio |

All errors log with context (no secrets/audio bytes) and propagate; no silent `except`.

---

## 12. Migration & Compatibility

- **DB**: `PRAGMA user_version` migration in place; V1 rows untouched; new columns defaulted (`language_directive='auto'`, `last_language=''`, `voice_route_json='{}'`).
- **Config**: existing `LLM_*`, `STT_*`, `TTS_ENGINE`, `DEFAULT_VOICE_ID`, `VOXPILOT_ACCESS_TOKEN`, `VOXPILOT_DATA_DIR` keep working; V1 LLM env seeds `env-default` provider on first V2 start. New optional env: `VOXPILOT_SECRET_KEY`, `VOXPILOT_LANGUAGE_DIRECTIVE`, `VOICE_FALLBACK_MODE`, `EDGE_TTS_ENABLED` (seed only; DB settings are runtime source of truth).
- **API**: existing `/api/voices`, `/api/conversations`, `/api/system/*`, `/ws` frames stay backward compatible; new fields/events are additive except hardware tier enum values (V2 replaces V1 tier IDs and updates frontend/tests). `llm_provider` WS `set_config` addition is optional.
- **V1 `.voxpersona`**: canonical VoxForge envelope + legacy flat shape, hex/base64 audio, metadata preservation unchanged; regression fixture remains.
- **License**: AGPL-3.0-only remains; new dependency `cryptography` and optional extras (`edge`: `edge-tts`, `soundfile`) documented in `pyproject.toml` and third-party notices as needed.

---

## 13. Testing & Verification

### Backend (`pytest`, `ruff`, strict `mypy`)

- Migration: fresh DB creates V2 schema; V1 DB upgrades in place idempotently; re-connect is safe.
- Secrets/vault: Fernet round-trip, env-ref fallback, redaction in provider/settings responses, no key in logs/errors.
- Providers/models: CRUD, validation, delete-in-use 409, discovery with mocked HTTP transport, test connection, manual model add, capability learning on tool-unsupported 400 (retry once + cache `supports_tools=0`), env seed.
- Orchestrator: per-conversation model selection, cost/pricing_known, language prompt, tools disabled for known `supports_tools=0`.
- Language: script table (all listed scripts), mixed-script/tie handling, tag normalization, directive override, voice vs typed resolution, persistence.
- TTS router: clone exact, clone cross-lingual, no clone engine → language fallback (local/Edge/remote), strict block, preset mismatch, preset engine unavailable, preferred engine, Edge disabled, no engine error; `voice_route` emitted before audio; preview headers/503.
- Edge adapter: mocked synthesis + MP3/WAV decode path, missing extra error, cross-script segmentation case, network failure notice.
- Remote TTS adapter: request shape, voice_map selection, response decode, key server-side.
- STT: rescue triggers only on uncertain/empty/unavailable + min duration; no remote call on confident transcript; failure keeps local + notice; timeout/cancel; settings redaction.
- Installer: restricted ack required, checksum mismatch deletes temp, cancel cleans temp, disk space check, URL allowlist, job state transitions.
- Hardware: four tier boundary tests mirroring VoxForge criteria (8 GB+16 GB RAM, 4 GB or 12 GB RAM, AVX2/NEON or 6 GB RAM, else minimal); SIMD/accelerator probe parsing with mocks.
- WS: `set_config` model/language validation, `session_ready`/`config_updated` fields, `voice_route`, `transcript.language_source`, metrics fields, interrupt cancels STT rescue/TTS cleanly.

### Frontend (`typecheck`, `lint`, `vitest`, `build`)

- Provider form validation + write-only key behavior; model picker selection/disabled reasons; settings tabs; language pill; voice badges (`Clone ready`/`Fallback only`); fallback banner; engine installer consent/progress/cancel; RTK Query invalidation/polling; existing tests updated for new hardware tier enum.

### End-to-End (`/verify`)

Walk in real Chromium and save `verify/v2-step-*.png`:

1. Configure a local/mock OpenAI-compatible provider (or existing local provider), test connection, discover/enter model, pick default; console clean.
2. Switch model per conversation, reload, confirm persisted selection; send a text turn and see reply.
3. Import canonical `.voxpersona` fixture; verify cloned voice badges; send Malayalam text and/or select language directive; verify clone route or visible fallback banner; inspect network/WS events.
4. Enable Edge TTS with consent (or verify disabled-by-default state); confirm Edge voices appear as presets and are never labeled cloned; verify fallback badge.
5. Open Engines tab: verify tier card, engine licenses/sizes, restricted-license consent modal, cancel/progress path (mock or real small artifact); confirm no automatic download on startup/import.
6. Toggle remote STT rescue (with a mock endpoint) and verify uncertain audio triggers it while confident speech does not.
7. Mobile viewport smoke check; zero red console errors; backend `pytest`/`ruff`/`mypy` and frontend `typecheck`/`lint`/`test`/`build` all green.

Latency budgets preserved when local clone engine is installed: first audio < 900 ms GPU / < 1500 ms CPU; barge-in cut < 50 ms; remote Edge TTS latency is excluded from local budget and labeled as network.

---

## 14. Boundaries & Deferred Work

### Always

- Keep API keys server-side; redact in responses/logs/errors; encrypt stored secrets.
- Emit structured errors/notices for every fallback, rescue failure, missing engine, unsupported tool.
- Validate provider URLs (`http(s)` only, no credentials), installer URLs (catalog allowlist, HTTPS, SHA-256), and `fetch_page` SSRF rules.
- Keep `.voxpersona` import standalone and path-only bundles rejected.
- Keep Edge/remote speech off by default with explicit consent disclosure.
- Preserve AGPL-3.0-only and clean-room identity.

### Ask First

- Installing optional multi-GB weights or gated/restricted-license models (UI consent; no silent auto-install).
- Enabling remote STT rescue / Edge TTS / remote TTS for the first time (explicit toggle + disclosure).
- Any future feature that sends audio or conversation content to a new third-party service.

### Never

- Implement in-app mic cloning or runtime VoxForge dependency.
- Route `.voxpersona` clones to Edge TTS or a preset engine and claim the cloned voice was used.
- Return, log, or bundle API keys; store provider keys in plaintext.
- Swallow errors silently or fall back without an event/notice.
- Auto-download multi-GB weights on startup, import, or first chat.
- Expose unauthenticated access when bound beyond `127.0.0.1` without an access token.

### Deferred Beyond V2

- Native mobile wrapper, wake-word detection.
- Multi-tenant auth/OAuth/RBAC and billing.
- Distributed multi-node GPU workers.
- Third-party engine plugin loading from UI.
- Edge TTS + DSP morph approximation engine (only if ever added as a separate opt-in engine labeled approximate; not part of V2).

> Vision/camera image input moved to [SPEC-V3.md](SPEC-V3.md) Slice 1. Remaining V3 slices are listed there as deferred.
