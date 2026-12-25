# Capability Map: VoxPilot — V2

> Companion to [SPEC-V2.md](../SPEC-V2.md). V1 map: [capability-map.md](capability-map.md).

| Module ID | Responsibility | Depends On |
|---|---|---|
| `voice-profiles` | Existing `.voxpersona` canonical/legacy importer, normalized reference WAV storage, built-in presets; V2 adds capability-derived `compatible_engines`, `available_engines`, `fallback_only` and Edge virtual presets | `tts-registry` (for capability metadata) |
| `secrets-vault` | Fernet encryption at rest for provider/speech API keys (`VOXPILOT_SECRET_KEY` or `data/.voxpilot.key`), env-ref resolution, redaction helpers | — |
| `hardware-profiler` | Real CPU/RAM/SIMD/GPU/MPS probes; deterministic four-tier classification matching VoxForge; recommended STT/TTS placement and tier labels | — |
| `llm-registry` | SQLite `llm_providers`/`llm_models`, CRUD/test/discovery APIs, OpenAI-compatible and Anthropic adapters, capability learning (tools/stream usage), env-default seeding, per-conversation selection resolution, cost/pricing telemetry | `secrets-vault` |
| `language-resolver` | BCP-47 normalization, Unicode script detection, directive/STT/script/conversation/default resolution, engine language matching, LLM prompt directive | — |
| `stt-router` | Local `faster-whisper` default + optional OpenAI-compatible remote rescue policy (uncertain/empty/unavailable only), timeout/cancel, redacted config, metrics/notices | `secrets-vault`, `language-resolver` |
| `tts-registry` | Curated engine capability catalog, `TTSEngine` contract with language/capability metadata, local adapters (kokoro, piper incl. Malayalam preset, pocket-tts, chatterbox-nano/turbo/multilingual, qwen3-tts 0.6B/1.7B, indicf5, omnivoice), optional Edge TTS and OpenAI-compatible TTS adapters, routing + cross-lingual clone + visible language fallback, `voice_route`, preview headers/cache | `voice-profiles`, `language-resolver`, `hardware-profiler`, `secrets-vault` |
| `engine-installer` | Curated `engines.json` manifest validation, runtime state detection, async install jobs (HTTPS allowlist, disk-space check, SHA-256, restricted-license consent, gated-weight manual instructions, cancel/cleanup) | `hardware-profiler` |
| `orchestrator` | Existing streaming LLM + tool loop + spoken-text normalizer; V2 resolves selected provider/model, learns tool-less models with one retry + notice, injects language directive, records resolved model/language/route, pricing_known telemetry | `llm-registry`, `language-resolver`, `stt-router`, `tts-registry` |
| `realtime-gateway` | Existing REST + binary/JSON WS hub; V2 adds provider/model/settings/engines/conversation-PATCH routes, WS config model/language, `voice_route`, `transcript.language_source`, metrics fields, strict fallback errors, cancellation-safe STT rescue | `llm-registry`, `stt-router`, `tts-registry`, `engine-installer`, `orchestrator`, `hardware-profiler`, `secrets-vault` |
| `web-pwa` | Existing React 19 + Redux Toolkit + RTK Query PWA; V2 adds top-bar model picker + language pill, Settings tabs (Models/Speech & Language/Engines), Voice Library badges + Edge/remote presets, fallback banners, installer progress/consent UI, updated hardware tier types | `realtime-gateway` |

## Build Order

1. `secrets-vault`, `hardware-profiler` → `llm-registry` → `language-resolver` → `stt-router`
2. `tts-registry` (capability catalog + router + adapters) → `engine-installer`
3. `orchestrator` → `realtime-gateway` → `web-pwa`
4. Docs/migration + full `/verify` E2E

## Cross-Cutting Rules

- Secrets never leave backend; redaction tested.
- Every fallback/rescue/unsupported capability emits structured event + notice + log.
- Edge TTS and remote speech disabled by default; explicit consent toggle + disclosure.
- Weight downloads only on explicit user action; checksum + license consent enforced.
- Redux Toolkit + RTK Query only for frontend state; no alternate state library.
