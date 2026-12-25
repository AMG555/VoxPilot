# Capability Map: VoxPilot — V1

| Module ID | Responsibility | Depends On |
|---|---|---|
| `voice-profiles` | `.voxpersona` schema validation, audio extraction, local profile persistence, built-in voice catalog | — |
| `audio-vad` | Frame resampling (16 kHz mono), Silero neural VAD endpointing, pre-roll ring buffer, echo-safe barge-in detection | — |
| `speech-stt` | Hardware-tiered open-weight ASR (`faster-whisper`, `whisper.cpp`, `sherpa-onnx`), streaming/in-memory decoding, language detection, confidence gating | `audio-vad` |
| `speech-tts` | Hardware-tiered open-weight TTS (`chatterbox-turbo`, `qwen3-tts`, `omnivoice`, `kokoro-82m`, `piper`), standalone `.voxpersona` zero-shot synthesis, sentence streaming, preview cache | `voice-profiles` |
| `web-search` | Self-hosted `searxng` / `brave` / `tavily` search client, SSRF-safe page content extraction, normalized source citations | — |
| `orchestrator` | Streaming multi-provider LLM client, tool-calling agent loop, spoken-text normalizer, SQLite conversation/memory store | `web-search`, `speech-tts` |
| `realtime-gateway` | FastAPI REST API + binary/JSON WebSocket hub, hardware profiler, turn cancellation, rate/error handling, health & metrics | `audio-vad`, `speech-stt`, `speech-tts`, `orchestrator`, `voice-profiles` |
| `web-pwa` | Mobile-first React 19 + TypeScript + Redux Toolkit / RTK Query PWA, chat & citation UI, full-screen reactive Voice Orb mode, `AudioWorklet` capture/playback, `.voxpersona` uploader | `realtime-gateway` |

Build order: `voice-profiles, audio-vad, web-search -> speech-stt, speech-tts -> orchestrator -> realtime-gateway -> web-pwa`
