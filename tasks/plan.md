# Implementation Plan: VoxPilot — V1

Source spec: [SPEC.md](../SPEC.md)
Capability map: [spec/capability-map.md](../spec/capability-map.md)

## Overview

Build VoxPilot V1 as a self-hosted, real-time conversational AI voice and chat web application (PWA for desktop and mobile phones). VoxPilot keeps voice cloning strictly in VoxForge and imports exported `.voxpersona` bundles directly, executing open-weight STT (`faster-whisper`) and TTS (`PocketTTS`, `Chatterbox-Turbo`, `Qwen3-TTS`, `Kokoro-82M`, `Piper`) locally at `$0/min` speech cost while delegating text reasoning and tool calls to any user-configured text LLM and self-hosted web search (`SearXNG` with built-in DuckDuckGo/HTML fallback).

## Architecture Decisions

- **Backend**: Python 3.11+ (`FastAPI` + `uvicorn` + `aiosqlite` WAL) for native integration with PyTorch/ONNX open-weight STT/TTS libraries and async streaming.
- **Zero-VoxForge Runtime**: `.voxpersona` bundles store `reference_audio_base64`, `reference_transcript`, and metadata; `voice-profiles` extracts normalized WAVs locally (`data/voices/<id>/ref.wav`) and pre-caches speaker conditioning state without any VoxForge connection.
- **Hardware-Aware VRAM Placement**: Startup probe classifies CPU-only, 4 GB Entry GPU (keeps STT on CPU `int8` when cloned TTS needs CUDA VRAM), and >= 8 GB Pro GPU.
- **Transport**: Single binary/JSON WebSocket (`/ws`) with `[0x01]` client PCM16 16 kHz frames and `[0x02]` server PCM audio frames, avoiding base64 bloat and complex WebRTC TURN infrastructure on self-hosted servers.
- **Frontend State & Styling**: React 19 + TypeScript (strict) + Redux Toolkit + RTK Query (`@reduxjs/toolkit`, `react-redux`), Tailwind CSS neutral zinc/slate surface palette, `AudioWorklet` capture, scheduled Web Audio playback with instant `< 50 ms` barge-in stop, and PWA mobile polish.
- **Access & Search Defaults**: Optional `VOXPILOT_ACCESS_TOKEN` gate for remote Tailscale/HTTPS access; `SearXNG` primary search when `SEARXNG_URL` is configured with built-in DuckDuckGo HTML fallback when running natively without Docker.

## Task List

### Phase 1: Foundation & `.voxpersona` Importer
- [ ] Task 1: Backend project skeleton, config/hardware profiler, SQLite schema, and health/system routes
- [ ] Task 2: `.voxpersona` validator, audio normalizer, SQLite repository, and `/api/voices` endpoints

### Checkpoint: Foundation
- [ ] Backend `pytest` for hardware, DB, and `.voxpersona` import passes

### Phase 2: Speech Engines (VAD, STT, Open-Weight TTS)
- [ ] Task 3: Silero neural VAD (`onnxruntime` + deterministic fallback), pre-roll buffer, and barge-in gate
- [ ] Task 4: Open-weight STT (`faster-whisper`) and multi-engine TTS (`PocketTTS`, `Chatterbox-Turbo`, `Qwen3-TTS`, `Kokoro-82M`, `Piper`) with speaker cache and sentence chunker

### Checkpoint: Speech Layer
- [ ] VAD, STT, TTS router, and chunking unit tests pass

### Phase 3: Search, Orchestrator & Realtime Gateway
- [ ] Task 5: Web search service (`SearXNG` + DuckDuckGo fallback), SSRF-safe `fetch_page`, and `SpokenTextNormalizer`
- [ ] Task 6: Streaming multi-provider LLM orchestrator, tool loop, memory compaction, `/api/conversations`, and `/ws` binary/JSON hub

### Checkpoint: Full Backend
- [ ] Backend `pytest`, `ruff check`, and `mypy` pass cleanly

### Phase 4: Frontend PWA & Voice Call UI
- [ ] Task 7: Vite + React 19 + TypeScript + PWA setup, Redux Toolkit store, RTK Query API slice, optional access token gate
- [ ] Task 8: Chat workspace UI (day-grouped sidebar, streaming markdown, citation drawer, floating composer, `.voxpersona` Voice Library & Settings modal)
- [ ] Task 9: Real-time Voice Mode (`AudioWorklet`, binary `wsClient`, `playbackManager` barge-in, full-screen reactive Voice Orb overlay, `useWakeLock`)
- [ ] Task 10: Deployment assets (`docker-compose.yml`, `.env.example`, `run.ps1`, `run.sh`, `README.md`)

### Checkpoint: Full Stack Build & Tests
- [ ] Frontend `typecheck`, `lint`, `vitest`, and `vite build` pass cleanly

### Phase 5: End-to-End Verification (`/verify`)
- [ ] Task 11: Start live backend + frontend, verify chat + citations, `.voxpersona` upload/preview, mobile viewport, and Voice Orb UI in real Chromium with screenshots and zero console errors

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Optional multi-GB TTS packages missing in lightweight dev/CI environment | High | Lazy-import optional engines (`pocket-tts`, `chatterbox`, `qwen-tts`, `kokoro-onnx`), report availability cleanly via `/api/system/hardware`, provide working `kokoro`/`piper` and test-safe engine interface |
| 4 GB VRAM OOM when loading STT + TTS on GPU simultaneously | High | Hardware tier planner keeps STT on CPU `int8` by default when VRAM <= 5 GB and cloned GPU TTS is selected |
| Speaker echo triggers false barge-in on phones | Med | Require browser `echoCancellation: true` + sustained Silero speech probability threshold (`>= 0.75` over `>= 6` frames) while assistant speaks |
| Plain HTTP blocks phone microphone access | Med | Document & configure Caddy automatic HTTPS / Tailscale Serve in `docker-compose.yml` and `README.md` |
