# Optimization and lightweightness

VoxPilot aims to stay **easy to install on ordinary hardware** and **honest about where its time goes**. Optimizations here reduce download size, memory churn, and avoidable latency — they do **not** turn local cloned speech into a real-time product. On a 4 GB GTX 1650, OmniVoice still takes tens of seconds per spoken reply; see [Hardware and latency](hardware-and-latency.md).

This page records what is optimized, the measured bundle sizes, and why **no new Rust** was added.

---

## 1. Design choices that keep VoxPilot lightweight

| Choice | Effect |
| --- | --- |
| **No bundled model weights** | The repo and base install ship code only. Model weights are downloaded only when you explicitly click **Install** in Settings → Engines (SHA-256 verified, cancellable), or manually for gated engines. Startup, chat, voice import, and the one-click installer never download weights. |
| **Tiered optional extras** | Core backend (`fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `aiosqlite`, `httpx`, `numpy`, `python-multipart`, `beautifulsoup4`, `cryptography`) runs chat and the API. `[speech]` adds CPU speech packages (Faster-Whisper/CT2, ONNX Runtime, Kokoro-ONNX, Piper); `[edge]` adds Edge TTS + soundfile; `[cloning]` adds the large cloning runtimes (Pocket TTS, Chatterbox, Qwen3-TTS, soundfile) and is **not** installed by default. |
| **Prebuilt static PWA** | The production backend serves `frontend/dist`; no Node.js runtime is needed after install. The PWA is installable and works offline for the shell after the service worker caches it. |
| **Single process** | One FastAPI/uvicorn process handles REST, the binary/JSON WebSocket, SQLite WAL, and engine orchestration. No Redis, message queue, or separate frontend server is required for a native install. |
| **Remote speech off by default** | Edge TTS, remote STT rescue, and remote TTS are explicit opt-ins. They are not needed for offline local operation and add no background traffic or dependencies until enabled. |
| **Single Docker Compose topology** | `voxpilot` (multi-stage Node 22 build, Python 3.11 slim runtime with `[speech]` only) + bundled SearXNG + Caddy HTTPS for phones. No cloning/Edge packages are baked into the default image. |
| **No heavy frontend state library** | Redux Toolkit + RTK Query only; React 19 + Tailwind CSS v4. Modals, the markdown renderer, and the Voice Orb overlay are lazy-loaded `React.lazy` chunks. |

---

## 2. Frontend bundle sizes (measured build)

From `npm run build` in `frontend/` (Vite 6.4.6, 1,889 modules transformed). Sizes are Vite's reported raw / gzip bytes; hashes change on rebuilds.

### Initial load (what the first screen needs)

| Asset | Raw | Gzip |
| --- | --- | --- |
| `assets/index-*.js` (app code) | 85.93 kB | 25.08 kB |
| `assets/react-vendor-*.js` (React 19, ReactDOM, Redux Toolkit, React-Redux) | 319.33 kB | 101.81 kB |
| `assets/icons-*.js` (Lucide icons used by the shell) | 22.94 kB | 5.10 kB |
| `assets/index-*.css` (Tailwind v4 output) | 39.99 kB | 7.48 kB |
| **Initial JS + CSS total** | **468.19 kB** | **139.47 kB** |

### Deferred chunks (loaded on demand)

| Asset | Raw | Gzip | When it loads |
| --- | --- | --- | --- |
| `assets/MarkdownContent-*.js` (react-markdown + remark-gfm + micromark stack) | 169.03 kB | 51.53 kB | On the first assistant message that renders markdown |
| `assets/SettingsModal-*.js` | 72.25 kB | 14.31 kB | When Settings opens |
| `assets/VoiceLibraryModal-*.js` | 16.99 kB | 5.11 kB | When Voice Library / Speech Studio opens |
| `assets/VoiceOrbOverlay-*.js` | 10.25 kB | 3.48 kB | When Voice Call opens |

All JS chunks total ~696.7 kB raw / ~206.4 kB gzip; with CSS, ~736.7 kB raw / ~213.9 kB gzip. The PWA service worker precaches **13 entries (~725.26 KiB raw)** for offline shell use (HTML, precache JS/CSS, capture worklet, icon, manifest, register script). The social preview image `og-preview.png` (~444 kB) is a static public asset for link previews and is not precached.

### Verified lazy-markdown fix

During this pass, inspection of the built `index-*.js` showed it still contained a static `import{j as m}from"./markdown-*.js"` — Rollup's object-form `manualChunks` had pulled the shared `react/jsx-runtime` into the `markdown` chunk, forcing the full 168.7 kB markdown chunk to load on startup.

The fix in `frontend/vite.config.ts` replaces the object form with a function that assigns only React/Redux modules to `react-vendor` and `lucide-react` to `icons`; markdown dependencies are left to Rollup's dynamic-import chunking. The rebuilt output was re-verified:

- `index-*.js` imports only `react-vendor-*.js` statically; `MarkdownContent-*.js` and all markdown dependencies are behind `import("./MarkdownContent-....js")` inside `React.lazy`.
- Initial JS dropped from the pre-fix startup graph (~596 kB raw / ~185 kB gzip across index + markdown + vendor + icons) to **~428 kB raw / ~132 kB gzip**, while the markdown chunk is genuinely deferred (~51.5 kB gzip saved from first load).
- Settings, Voice Library, and Voice Orb remain dynamic imports; tests (`frontend/src/tests`) mock or render them through Suspense as before.

Other frontend work in this pass:

- Lazy-loaded `MarkdownContent` via `React.lazy` + `Suspense` in `MessageBubble.tsx` (plain-text fallback until loaded).
- Removed stale UI metadata/claims from `index.html`, `vite.config.ts` PWA manifest, and the welcome copy; added PWA `description` as "Experimental self-hosted voice companion with cloned voices and chat".
- Kept the existing manual chunk split for `react-vendor` and `icons` so vendor code caches separately from app code.

---

## 3. Backend, speech, and pipeline optimizations

These are existing implementations verified in this repo; numbers are measured on the reference host (12-core AVX2 CPU + 4 GB GTX 1650) and detailed in [Hardware and latency](hardware-and-latency.md).

### Edge TTS (optional remote preset, fastest path)

- Direct aiohttp Edge WebSocket client with **connection pooling/reuse** (max 2 idle connections, max age ~150 s, idle TTL 45 s, open lock).
- **Prewarm** while the LLM is thinking; incremental audio delivery.
- Measured result: 5 real-LLM prompts optimized median **2.53 s first audio / 5.23 s complete** (best pooled 1.74 s first audio); internal mock-LLM probe first audio **393–437 ms** after text. Upstream stalls/timeouts up to ~15 s still occur and surface as explicit notices.

### OmniVoice local cloning (GTX 1650 4 GB)

- **Fast decoder** (`omnivoice_fast.py`): single-sequence decode with **CUDA graph** capture for the unconditioned guidance forward, cached by token length (up to 3 graphs), with fallback to stock decode on any runtime error.
- **Throughput-probed dtype** (`_pick_cuda_dtype`): probes fp16/bf16/fp32 with a 2048×2048 matmul; **fp32** was selected on the GTX 1650 (measured ~14% faster than bf16 there), while larger GPUs can choose fp16/bf16.
- **Bundle-default `num_step`** (`24` for the verification bundle, fallback `16`) with an opt-in **Settings → Speech & Language → OmniVoice Clone Speed** override (`0` keeps the bundle default; `4–64` overrides all OmniVoice voices). Lower steps reduce warm synthesis time roughly proportionally: a single-prompt warm direct-synthesis probe on the reference GTX 1650 measured **~10.2 s at 24 steps vs ~4.3 s at 12 steps** for a 55-character English sentence (LLM/VAD/playback excluded). The tradeoff is **not listener-validated** and may reduce similarity/prosody/stability; default `0` leaves imported voice quality untouched. Seeded by `OMNIVOICE_NUM_STEP`; UI changes persist in SQLite.
- **Audio tokenizer offload to CPU** on 4 GB VRAM cards so weights fit in VRAM; automatic offload fallback when `device_map="auto"` is needed.
- **Session prewarm**: OmniVoice and other prewarm-capable engines start loading on WebSocket session start, config changes, and turn start — reducing (not eliminating) cold waits within a session.
- **Per-engine synthesis lock**: serializes local engine calls so concurrent WebSocket and HTTP (Speech Studio) requests do not race weights or exhaust VRAM.
- **Prompt conditioning** (`prompt_conditioning.py`): derived at prompt-build time without mutating the stored `.voxpersona` bundle or reference WAV. When a reference clip is longer than OmniVoice's 3–10 s recommendation, VoxPilot selects a sentence-aligned slice scored against the full reference's median F0/spectral centroid. This keeps decode prompts shorter without requiring profile edits.

Honest note: these changes reduce warm OmniVoice latency to ~16.4 s first audio / ~32.2 s complete for a ~3 s voice reply on the 4 GB GTX 1650. That is still **experimental, non-real-time** performance. Higher-end CUDA GPUs (8 GB+, especially 12–16 GB+ tensor-core cards) are expected to be substantially faster — the estimator shows wide, unmeasured VRAM-class bands — but no high-end GPU was benchmarked here, and even a fast GPU still waits per sentence because OmniVoice is non-streaming. A streaming engine or short CPU/Edge preset voice is the practical path for quicker non-clone interaction; the opt-in OmniVoice step override is the main quality/speed lever for local cloning.

### Pocket TTS Multilingual (CPU streaming)

- Offline-only config copy with absolute local paths (remote URLs/missing files rejected).
- Token-based text pre-split under the engine's 42-token ceiling.
- PCM mixing gain/ceiling handling and 80 ms streaming chunks.
- Measured warm: ~2.0 s for 3.2 s audio, ~0.3–0.5 s to first chunk; cold ~16.9 s. Malayalam quality caveat is documented in [Hardware and latency](hardware-and-latency.md) and routing prefers OmniVoice/IndicF5 for `ml-IN` clones.

### General speech pipeline

- **Engine-aware sentence chunking**: streaming engines synthesize early chunks from partial LLM text; non-streaming engines chunk per sentence, so audio starts as soon as the first sentence is ready instead of waiting for the whole reply.
- **Generalized prewarm** for every prewarm-capable engine.
- **VAD tuning**: default `VAD_SILENCE_MS=320` (down from 420 ms) saves ~100 ms per voice turn; barge-in contract and sustained-speech gate preserved.
- **Playback tuning**: `AudioContext({ latencyHint: 'interactive' })`; first chunk scheduled at +5 ms instead of +15 ms; iOS Safari unlock kept.
- **Skip default-language reminders**: pure default-English turns skip extra spoken-style instructions; non-default language and voice-mode reminders are appended in-flight to the latest user message only so stored history stays clean.
- **Token/cost bounding**: latest-turn image history windowing and rolling memory compaction keep prompt size flat as conversations grow (helps cost and TTFT, not a fix for TTS latency).
- **Edge TTS / remote STT / remote TTS guards**: remote TTS responses capped at 20 MB; SSRF checks on every `fetch_page` redirect hop; `.voxpersona` imports capped at 25 MB; image attachments capped at 4 × 4 MB / 8 MB total with magic-byte checks.
- **Local cloning timeout handling**: WebSocket TTS stall guard is engine-aware so slow local clone synthesis is not killed mid-synthesis; remote stall detection remains in place.

### Backend request overhead

The FastAPI/aiosqlite layer is not the bottleneck for voice replies. In the latency optimization round, REST endpoints measured in the low-millisecond to ~20 ms range (for example health median 2.7 ms; voices list ~12 ms), and internal no-TTS first-delta probes were ~15–35 ms depending on path. By contrast, local clone TTS is tens of seconds. Optimizing Python JSON/SQLite further would not materially change end-to-end perceived latency today.

---

## 4. Why no new Rust code

**Decision: no new Rust component was added in VoxPilot for this pass.** Rust is allowed where it materially helps; here the evidence says it does not.

1. **Latency is dominated by TTS model inference, not the backend language.** The Python HTTP/WebSocket/SQLite layer is in the millisecond range; local clone synthesis is 9–56 s depending on reply length, and wake/load is ~67–100 s cold. Rewriting request handling or the TTS scheduler in Rust would not move those numbers unless Python model inference itself were replaced.
2. **The speech engines are Python/CUDA ecosystems.** OmniVoice, Pocket TTS, Chatterbox, Qwen3-TTS, IndicF5, Faster-Whisper, Kokoro-ONNX, and Piper are Python packages (often with PyTorch/CUDA/ONNX native libraries underneath). A Rust orchestrator would still run Python workers (via subprocess/FFI) or drop engines, adding packaging and failure surface without removing the model's runtime cost.
3. **Install simplicity favors the existing Python path.** The one-click installers create a Python venv, install editable extras, build the static frontend, and start uvicorn. Requiring `rustc`/`cargo` or shipping prebuilt per-platform binaries would make installs harder for non-technical users; VoxPilot has no published release binaries yet.
4. **Frontend is already small and static.** Initial JS+CSS is ~139 kB gzip, markdown/settings/voice modals are deferred, and there is no server-side rendering or CPU-heavy browser loop that Rust/WASM would accelerate.
5. **VoxForge already provides Rust where it paid off.** VoxForge uses a native Rust core + resident Piper C++ worker for its studio/daemon because it bundles native DSP/TTS components. VoxPilot integrates Python speech runtimes and deliberately stays single-process Python + prebuilt PWA; duplicating VoxForge's Rust layer here would add maintenance and FFI/process boundaries for no measured latency win. (VoxForge is only needed to create/export `.voxpersona` bundles; it is not a runtime dependency.)

### What would justify a Rust rewrite later

Revisit only after profiling shows a concrete, material bottleneck — for example:

- Backend overhead becomes a significant share of turn latency for a real workflow (e.g., base64/audio decoding of huge bundles or many concurrent WebSocket sessions pinning CPU).
- A specific hot loop (e.g., streaming audio resampling or a DSP step) is CPU-bound and benchmarkable in isolation.
- Prebuilt cross-platform binaries become a release goal and the distribution/update story justifies a compiled component.

Any such change should ship with a before/after benchmark and keep the existing Python engines functional. At current measurements, the bar is not met.

---

## 5. Reproduce the measurements

From a clean checkout:

```powershell
# Frontend production build and chunk sizes
cd frontend
npm run build

# Backend tests, lint, strict typecheck (from backend/)
cd ..\backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app

# Frontend typecheck, lint, tests, build (from frontend/)
cd ..\frontend
npm run typecheck
npm run lint
npm test
npm run build
```

For latency on your own machine:

- **Choose a faster path or opt into speed/quality tradeoff.** CPU-streaming Pocket TTS Multilingual reaches first audio in roughly 2–3 s warm for a short turn (direct engine first chunk can arrive sooner) but is not your OmniVoice clone and has weak Malayalam quality; an explicitly enabled Edge preset is network-dependent, never clones, and can take a few seconds. For OmniVoice itself, **Settings → Speech & Language → OmniVoice Clone Speed** can lower denoising steps (e.g. 12–16 instead of the bundle's 24): warm synthesis gets roughly proportionally faster, but similarity, prosody, or stability may degrade and this has not been listener-validated. Default `0` preserves the bundle setting. A high-end CUDA GPU is expected to be much faster, but that is an unmeasured scaled estimate in this repo, not a real-time promise.
- **Check your own hardware and timings.** Open **Settings → Engines** for the **Latency estimate (experimental)** panel and **Settings → Diagnostics** for the last-turn waterfall.
- Run the same cloned-voice prompt twice: the first includes cold load, the second is warm. Compare `Settings → Diagnostics` TTS TTFA / total timing and audio duration.
- Measure short replies separately from long two-sentence replies; non-streaming engines wait for the first sentence before any audio exists.

## See also

- [Install VoxPilot](install.md)
- [Voice cloning with VoxForge → VoxPilot](voice-cloning-voxforge.md)
- [Hardware and latency](hardware-and-latency.md)
- [README](../README.md)
