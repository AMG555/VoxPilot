# Hardware and latency

VoxPilot is an **experimental** self-hosted voice companion. It is **not** a low-latency, real-time product:

> Experimental estimates, not guarantees. VoxPilot is an experimental voice companion, not a low-latency real-time product: local cloned speech can take **seconds to tens of seconds per sentence**, and models can take **a minute or more to load cold**. Ranges are derived from limited measurements on a 4 GB GTX 1650 host and scaled roughly for this hardware. Faster paths are CPU-streaming or Edge preset voices, and an opt-in lower OmniVoice step count trades possible quality loss for speed. Higher-end CUDA GPUs (8 GB+, especially 12-16 GB+ tensor-core cards) are expected to be substantially faster but have not been benchmarked here, so their ranges stay wide and unverified. Reply length, language, LLM provider, network conditions, and background load can change results substantially.

This page explains the hardware tiers, the engines, the measured reference numbers, how to choose a realistic path for your hardware, and how **Settings → Engines** derives the latency panel shown in the UI.

---

## 1. Hardware tiers

VoxPilot probes real hardware (CPU cores, RAM, CUDA/VRAM, Apple MPS, SIMD flags) and assigns the **first matching** tier — no fabricated GPUs. `/api/system/hardware` returns the profile, and **Settings → Engines** shows it in the UI.

| Tier | Host criteria (first match wins) | Local STT placement | Local TTS device | Recommended preset | Recommended clone engine |
| --- | --- | --- | --- | --- | --- |
| **Tier 1 Minimal** | Anything below Tier 2 | CPU `base` | CPU | Piper | none recommended (use optional Edge/remote presets) |
| **Tier 2 Standard** | AVX2 or NEON CPU, or **≥ 6144 MB RAM** | CPU `small` | CPU | Kokoro | Chatterbox Nano |
| **Tier 3 Pro** | CUDA/MPS GPU with **≥ 4096 MB effective VRAM**, or **≥ 12288 MB RAM** | CPU `small` | GPU (`cuda`/`mps`) when present, else CPU | Kokoro | Qwen3-TTS |
| **Tier 4 Enterprise** | CUDA/MPS GPU with **≥ 8192 MB effective VRAM** **and** RAM **≥ 16384 MB** | GPU `large-v3-turbo` | GPU | Kokoro | Qwen3-TTS |

Notes:

- For Apple MPS, effective VRAM is the unified RAM size.
- **Tier 3 deliberately keeps STT on CPU** (`small`, int8) so cloned TTS has VRAM headroom on 4 GB GPUs. Do not change that default unless you have measured headroom.
- `recommended_tts_engines`: Tier 1 `piper, edge-tts`; Tier 2 `piper, pocket-tts, kokoro, edge-tts`; Tier 3 `kokoro, piper, pocket-tts, edge-tts`; Tier 4 `qwen3-tts, kokoro, piper, edge-tts`.
- Tier defaults can be overridden with `STT_ENGINE`, `STT_MODEL`, `STT_DEVICE`, and `TTS_ENGINE`.
- Hardware detection can report CPU-only if the GPU/driver is unavailable (`nvidia-smi` failure, disconnected laptop GPU, missing CUDA PyTorch). In that case the UI shows CPU estimates, not GPU estimates.

---

## 2. Choosing a path and what to expect

There is no setting that makes a 4 GB GPU run OmniVoice in real time. Pick the path that matches what you need:

| Path | Best for | Honest expectation |
| --- | --- | --- |
| **CPU streaming preset/clone** (Pocket TTS Multilingual; lighter Kokoro/Piper presets) | Quick short exchanges and supported languages where the preset/voice quality is acceptable | ~2–5 s for a short turn warm, but **not your imported clone** unless using Pocket cloning, and Pocket's Malayalam quality is weak. |
| **Edge TTS preset** (optional, network) | Quick replies when sending text to the remote Edge service is acceptable | ~2–6 s typical in measured runs; network-dependent with observed stalls up to ~15 s; **never clones**. |
| **Local clone on 4 GB GTX 1650** | Experimental narration, thoughtful/asynchronous replies, testing a `.voxpersona` voice | ~16 s first audio / ~32 s complete for a ~3 s reply; ~51–57 s complete for an 11–13 s typed reply; ~67–100 s cold. |
| **Local clone on 6–8 GB CUDA GPU (estimated)** | Same, with some headroom | Scaled ~12–15 s / ~23–29 s first/complete for ~3 s; unmeasured VRAM-class estimate. |
| **Local clone on 8–12 GB CUDA GPU (estimated)** | Faster local clone on common mid/high cards | Scaled ~9–11.4 s / ~17.4–21.6 s for ~3 s; unmeasured. High-end cards in this class may be faster. |
| **Local clone on 12–16 GB CUDA GPU (estimated)** | Likely much faster local clone | Wide scaled band ~6–11.4 s / ~11.6–21.6 s for ~3 s; unmeasured. |
| **Local clone on 16 GB+ CUDA GPU (estimated)** | Expected substantially faster local cloning | Wide scaled band ~4.5–9.5 s / ~8.7–18 s for ~3 s; ~7.5–16.5 s / ~14.4–29.5 s for 11–13 s; ~18–50 s cold. **Not benchmarked here.** Fast tensor-core cards may be much faster than this band; lower-tier 16 GB cards may be slower. |

**How to use it with honest expectations:**

- Start with **short replies** and one of the faster non-clone paths if you want back-and-forth chat. Use local cloned voices for narration, drafting, or asynchronous messages where 10–60 s is acceptable.
- **Check your own hardware.** Open **Settings → Engines** for the experimental latency band and **Settings → Diagnostics** for actual last-turn timing. On a high-end GPU, measure warm turns twice (first includes cold load).
- **Opt into faster OmniVoice synthesis if you accept quality risk.** **Settings → Speech & Language → OmniVoice Clone Speed** sets a global OmniVoice denoising-step override: `0` keeps each voice bundle's default (the verification bundle uses 24; fallback 16) and `4–64` overrides it. Lower values reduce warm synthesis time roughly in proportion to the steps — a single-prompt warm probe on the 4 GB GTX 1650 measured ~10.2 s at 24 steps vs ~4.3 s at 12 steps for a 55-character English sentence (direct synthesis; LLM/VAD/playback excluded) — but may degrade voice similarity, prosody, or stability. **This tradeoff has not been listener-validated.** The same setting can be seeded with `OMNIVOICE_NUM_STEP` in `.env`; changes made in the UI are stored in SQLite and take precedence.
- **Powerful GPUs:** VoxPilot's estimator does not claim measured numbers for them. It uses rough, wide VRAM-class bands and explicitly labels them `hardware_scaled`/unmeasured. High-end CUDA cards are expected to be much faster than the 4 GB reference, and a strong tensor-core card may even beat the displayed low end, but no high-end GPU benchmark or real-time guarantee exists in this repository. Even fast GPUs still wait for a whole sentence because OmniVoice is non-streaming.

---

## 3. Measured reference numbers

All numbers below are from local verification runs in this repository (reports are written under gitignored `verify/`, not shipped). They are **reference points**, not promises, and they exclude browser audio-device output latency.

### Reference host

- **CPU/RAM:** 12 logical cores with AVX2, ~16 GB RAM
- **GPU:** NVIDIA GeForce GTX 1650, 4 GB VRAM (reported as **Tier 3 Pro**)
- **Local clone:** imported `tstclone222` bundle, routed to **OmniVoice** with the fast decoder (`num_step=24`, CUDA fp32, CUDA-graph cache, audio tokenizer offloaded to CPU on 4 GB VRAM)
- **STT in the voice-turn measurement:** real-time paced 16 kHz PCM fake speech through local/remote mock STT (no physical microphone on the verification host; real microphone capture + real STT inference are not included in that number)
- **LLM:** remote text LLM provider; first-token contribution measured at roughly **1.7–3.2 s**

### Local cloned voice — OmniVoice on 4 GB GTX 1650 (warm)

| Scenario | First audio | Reply complete |
| --- | --- | --- |
| Voice turn, ~3 s spoken reply (2 chunks), after VAD turn end | **~16.4 s** | **~32.2 s** |
| Short Malayalam one-word reply `ശരി` | **~9.2 s** | **~10.1 s** |
| Typed text turn, 11–13 s English reply (2 chunks) | **27–31 s** | **51.5–56.6 s** |
| Cold lazy import + weight load (first use after backend restart) | **~67 s** (observed up to ~100 s) | — |
| 17-turn voice call, wall clock per turn | — | **~28.8–40.9 s/turn** |

Why the delays are structured this way:

- OmniVoice is a **non-streaming** engine: for multi-sentence replies, the first audio chunk exists only after the first sentence finishes synthesizing; sentence chunking means a reply is delivered in pieces (typically 2 chunks for two-sentence replies).
- On this host, **TTS generation dominates** latency. VAD, playback scheduling, and LLM time are small by comparison.
- The Chat UI's `Speaking` status can appear before audio actually exists; the **first audio** row is the honest wait until audible speech starts.
- The imported profile stores the full reference audio (up to 8 extra samples supported) and is never mutated. Because OmniVoice recommends 3–10 s prompt clips, VoxPilot derives a sentence-aligned 3–10 s conditioning slice at prompt-build time from the reference transcript, choosing the slice whose median F0 and spectral centroid best match the full reference. This is automatic and does not require re-importing or editing the `.voxpersona` bundle.

### Local CPU streaming — Pocket TTS Multilingual

Measured on the same 12-core AVX2 CPU, warm:

| Scenario | Result |
| --- | --- |
| `POST /api/tts` warm synthesis (3.2 s audio) | **~2.0 s** total |
| Streaming first 80 ms chunk | **~0.3–0.5 s** after text |
| Voice turn over WebSocket (0.96 s reply `ശരി`) | **2.25 s first audio** / **3.22 s complete** (includes LLM first token) |
| Cold start (lazy import + load) | **~16.9 s** |
| Engine adapter frame timing (3.1 s audio, max 1 decoder frame/call) | **0.28–0.48 s first chunk** / **2.2–2.5 s total** |

Caveats:

- Pocket TTS Multilingual is a community 6-layer CPU finetune covering English, Hindi, Marathi, Kannada, Tamil, Telugu, and Malayalam (~418 MiB weights, CC-BY-4.0). Upstream/community model documentation reports weaker Malayalam quality (WER ~23.7%, prompt similarity ~0.863, UTMOS ~3.63), and the recorded user quality check said the Malayalam output did **not** match the imported clone. VoxPilot therefore routes `ml-IN` clones to OmniVoice/IndicF5 first by default; Pocket remains an explicit option and is fast for supported languages where its quality is acceptable.
- No human listener validation of every language/engine pair exists in this repo; automated checks only confirm routing, audio format, and non-silent output.

### Optional remote preset — Edge TTS (network, never cloning)

| Scenario | Result |
| --- | --- |
| 5 real-LLM prompts, optimized path | median **2,533 ms first audio** / **5,235 ms complete** (best pooled run 1,739 ms first audio) |
| Internal mock-LLM probe (20 ms LLM delta) | first audio **393–437 ms** after text |
| Voice turn observed live | **~3.5 s first audio** |
| Upstream stalls/timeouts | observed up to **~15 s**, surfaced as explicit notices (`TTS_SYNTHESIS_FAILED` / `TTS_UNAVAILABLE`) |

Edge TTS is disabled by default and requires explicit consent; text leaves the host. It cannot clone voices, and cloned reference audio is never sent to it. Some locales have no Edge voice (`pa-IN` returns `TTS_UNAVAILABLE`).

### Transport / capture / playback

- **VAD:** Silero VAD with `VAD_SILENCE_MS=320` default end-of-turn silence (previously 420 ms; 320 ms saved ~100 ms per voice turn).
- **Playback:** `AudioContext({ latencyHint: 'interactive' })`; first audio chunk is scheduled **+5 ms** ahead (reduced from +15 ms). Browser/audio-device output latency is not included in the numbers above.
- **Transport:** single WebSocket at `/ws` with binary PCM16 frames (tag `0x01` client capture, `0x02` server audio). Voice barge-in uses sustained speech above `VAD_BARGE_THRESHOLD` and drops audio from interrupted turns.
- **Edge TTS optimizations:** pooled Edge WebSocket connection reuse, prewarm while the LLM is thinking, incremental delivery.
- **STT caveat:** the reference voice-turn measurement used real-time paced fake speech; a real microphone, real Faster-Whisper inference, and real remote STT rescue latency are not included in that number.

---

## 4. Engine catalog

All 12 catalog engines are opt-in for weights; VoxPilot never downloads weights automatically. Sizes are catalog weight totals; Python package sizes are separate. **Settings → Engines** shows live status, licenses, languages, size, and install actions.

### Local preset engines (no cloning)

| Engine | Languages | Min tier | Weights | License / notes |
| --- | --- | --- | --- | --- |
| **Piper** | `en-US`, `ml-IN` | Tier 1 | 124 MB | MIT voices; `piper-tts` runtime GPL-3.0-or-later. Includes `ml_IN-arjun-medium`; CPU fallback. |
| **Kokoro 82M** | `en-US`, `en-GB`, `es`, `fr`, `hi`, `it`, `ja`, `pt-BR`, `zh-CN` | Tier 2 | 337 MB | Apache-2.0. Lightweight preset engine for 9 locales. |

### Local cloning engines (.voxpersona runtime)

| Engine | Languages | Min tier / VRAM | Weights | License / notes |
| --- | --- | --- | --- | --- |
| **Pocket TTS** | `en-US`, `fr-FR`, `de-DE`, `pt-BR`, `it-IT`, `es-ES` | Tier 2 / CPU | 225 MB (gated) | CC-BY-4.0 weights; package license varies. 100M CPU-first, ~6× realtime; cloning weights gated on Hugging Face (manual instructions). |
| **Pocket TTS Multilingual** | `en-US`, `hi-IN`, `mr-IN`, `kn-IN`, `ta-IN`, `te-IN`, `ml-IN` | Tier 2 / CPU | 418.1 MB | CC-BY-4.0 weights; community finetune; streaming (~0.25 s first chunk on CPU); weaker Malayalam quality; uses `pocket-tts` runtime. |
| **Chatterbox Nano** | `en-US`, `en-GB` | Tier 2 / CPU | 1,846 MB | MIT. 110M English CPU cloning, ~3× realtime on 8 CPU cores. |
| **Chatterbox Turbo** | `en-US`, `en-GB` | Tier 3 / 4096 MB | 2,843 MB | MIT. 350M English cloning for voice agents. |
| **Chatterbox Multilingual** | 23 languages (`ar-SA`, `da-DK`, `de-DE`, `el-GR`, `en-US`, `es-ES`, `fi-FI`, `fr-FR`, `he-IL`, `hi-IN`, `it-IT`, `ja-JP`, `ko-KR`, `ms-MY`, `nl-NL`, `no-NO`, `pl-PL`, `pt-BR`, `ru-RU`, `sv-SE`, `sw-KE`, `tr-TR`, `zh-CN`) | Tier 3 / 4096 MB | 3,053 MB | MIT. Upstream archived Aug 2026; maintenance warning. No Malayalam. |
| **Qwen3-TTS 0.6B Base** | `zh-CN`, `en-US`, `ja-JP`, `ko-KR`, `de-DE`, `fr-FR`, `ru-RU`, `pt-BR`, `es-ES`, `it-IT` | Tier 3 / 4096 MB | 2,396 MB | Apache-2.0. Streaming (~97 ms upstream claim); never selected for Malayalam/Hindi/Arabic. Tier 4 can use optional 1.7B Base checkpoint. |
| **IndicF5** | 11 Indic languages: `as-IN`, `bn-IN`, `gu-IN`, `hi-IN`, `kn-IN`, `ml-IN`, `mr-IN`, `or-IN`, `pa-IN`, `ta-IN`, `te-IN` | Tier 3 / 4096 MB | 1,338 MB (gated) | MIT model card; F5-TTS derivative provenance should be reviewed for commercial use. GPU strongly recommended; weights gated on Hugging Face. |
| **OmniVoice** | wildcard `*` (600+ languages; dialect/accent mapping built in) | Tier 3 / 4096 MB CUDA | 3,116 MB | Apache-2.0 code; **CC-BY-NC weights (non-commercial)**. Restricted: explicit acknowledgment required before install/routing. Runs on CUDA 4 GB+ with audio tokenizer offload; CPU synthesis unusable in testing. |

### Remote engines (off by default; never cloning)

| Engine | Coverage | Min tier | License / notes |
| --- | --- | --- | --- |
| **Edge TTS** | 312 bundled voice presets across 142 locales | Tier 1 | LGPL-3.0-only AND MIT client; remote service terms apply. Disabled by default (`EDGE_TTS_ENABLED=false`); text leaves the host; explicit consent; never cloning. |
| **OpenAI-compatible TTS** | `*` configured voices | Tier 1 | Provider terms apply. Configured in Settings → Speech & Language; API key encrypted server-side; preset/fallback only; never cloning; responses capped at 20 MB. |

Installing weights is always user-triggered from **Settings → Engines**: hardware/disk checks, HTTPS + SHA-256 allowlist, path containment, optional restricted-license acknowledgment, progress, and cancellation. The installer manages weights only — never `pip`/shell commands. Gated engines (IndicF5, legacy Pocket TTS cloning) show manual upstream instructions instead of an Install button. Missing Python packages show the matching `pip install -e ".[extra]"` hint in the engine card (the one-click installer installs `[speech,edge]`; `[cloning]` is opt-in, see [Install VoxPilot](install.md#enable-cloning-engines)).

---

## 5. How the latency estimator works

`GET /api/system/hardware` (auth required unless token is empty) and **Settings → Engines** include:

```json
{
  "tier": "tier_3_pro",
  "tier_label": "Tier 3 Pro",
  "latency_disclaimer": "Experimental estimates, not guarantees. …",
  "latency_estimates": [
    {
      "id": "local_clone_gpu",
      "label": "Local cloned voice (GPU, OmniVoice reference)",
      "basis": "measured_reference",
      "voice_turn_first_audio_ms": { "min_ms": 15000, "max_ms": 19000 },
      "voice_turn_complete_ms": { "min_ms": 29000, "max_ms": 36000 },
      "text_turn_first_audio_ms": { "min_ms": 25000, "max_ms": 33000 },
      "text_turn_complete_ms": { "min_ms": 48000, "max_ms": 59000 },
      "cold_start_add_ms": { "min_ms": 60000, "max_ms": 100000 },
      "reply_assumption": "…",
      "source_note": "…",
      "engine_reference": "…"
    }
  ]
}
```

![Settings Engines latency panel](screenshots/voxpilot-06-settings-engines.png)

*Settings → Engines on the 4 GB GTX 1650 reference host: the **Latency estimate (experimental)** panel with a **not real-time** badge, disclaimer, three estimate cards, assumptions, and source notes.*

### Estimate categories

- **GPU hosts (`cuda_available` or `mps_available`):**
  - `local_clone_gpu` — OmniVoice-class cloning, an **OmniVoice non-streaming** path.
  - `local_preset_cpu` — CPU streaming reference (Pocket TTS multilingual; Kokoro/Piper are lighter but were not timed on this host).
  - `edge_preset` — optional network preset, basis `network_dependent`.
- **CPU-only hosts:** no `local_clone_gpu` entry (GPU-only OmniVoice is not recommended without a GPU). You get `local_clone_cpu` (Pocket TTS multilingual CPU streaming reference, with a note that GPU-only clone engines are not recommended), `local_preset_cpu`, and `edge_preset`.

### Reference anchors and scaling

Measured anchors (GTX 1650 4 GB OmniVoice reference; 12-core AVX2 CPU Pocket reference; Edge real-LLM medians):

| Category | Voice first audio | Voice complete | Text first audio | Text complete | Cold start add-on |
| --- | --- | --- | --- | --- | --- |
| `local_clone_gpu` anchor | 15–19 s | 29–36 s | 25–33 s | 48–59 s | 60–100 s |
| `local_clone_cpu` / `local_preset_cpu` anchor | 2.0–3.2 s | 3.0–5.0 s | 2.0–3.8 s | 9.0–15 s | 12–22 s |
| `edge_preset` | 1.5–4.5 s | 4.0–8.5 s | 1.8–4.8 s | 7.0–14 s | 0–1.0 s |

Scaling factors:

- **CUDA clone:** 16 GB+ VRAM → wide `0.3–0.5` band (`hardware_scaled`, unmeasured); 12–16 GB → wide `0.4–0.6` band (`hardware_scaled`, unmeasured); 8–12 GB → `0.6` (`hardware_scaled`, unmeasured); 6–8 GB → `0.8` (`hardware_scaled`); 4–6 GB → `1.0` (`measured_reference` — matches the calibrated class); < 4 GB → `1.6` (`hardware_scaled`, may be unsupported). The lower end of a wide band scales the range's minimum, the upper end scales its maximum, so wider bands show honest uncertainty. **VRAM capacity is not a compute benchmark:** a fast card and a slow card with the same VRAM can differ substantially, and tensor-core architecture is not detected by the probe.
- **Apple MPS clone:** RAM ≥ 16 GB → `0.85`; otherwise `1.1` (`hardware_scaled`, not directly measured).
- **CPU preset/clone:** ≥ 8 cores with AVX2/NEON → `1.0` (`measured_reference`); ≥ 4 cores → `1.2`; otherwise `1.6`. CPU-only clone uses the same CPU factor.
- Ranges are rounded to the nearest **100 ms** (minimum 100 ms). `basis` is one of:
  - `measured_reference` — host matches the calibrated class.
  - `hardware_scaled` — rough estimate scaled from a different reference class, often unmeasured VRAM class.
  - `network_dependent` — remote Edge TTS; provider and network dominate.

`local_clone_gpu` uses the measured label only for the calibrated 4–6 GB class; all other CUDA estimates are labeled "hardware-scaled estimate" in the UI and include an unmeasured VRAM-class note in `source_note`. High-VRAM bands are intentionally wide — they are not claims that a specific GPU model was tested.

### Scaled CUDA estimate bands (derived from the 4 GB anchor)

| CUDA VRAM class | Scaling | ~3 s reply: first / complete | 11–13 s reply: first / complete | Cold-load add-on | Status |
| --- | --- | --- | --- | --- | --- |
| 4–6 GB | 1.0 | 15–19 s / 29–36 s | 25–33 s / 48–59 s | 60–100 s | **Measured reference** (GTX 1650 4 GB) |
| 6–8 GB | 0.8 | 12–15.2 s / 23.2–28.8 s | 20–26.4 s / 38.4–47.2 s | 48–80 s | Hardware-scaled, unmeasured |
| 8–12 GB | 0.6 | 9–11.4 s / 17.4–21.6 s | 15–19.8 s / 28.8–35.4 s | 36–60 s | Hardware-scaled, unmeasured |
| 12–16 GB | 0.4–0.6 | 6–11.4 s / 11.6–21.6 s | 10–19.8 s / 19.2–35.4 s | 24–60 s | Hardware-scaled wide band, unmeasured |
| 16 GB+ | 0.3–0.5 | 4.5–9.5 s / 8.7–18 s | 7.5–16.5 s / 14.4–29.5 s | 18–50 s | Hardware-scaled wide band, unmeasured |

Fast tensor-core cards may be substantially faster than the wide bands; lower-tier cards in a higher-VRAM class may be slower. Lowering OmniVoice steps with the opt-in speed control reduces synthesis time further at possible quality cost (not reflected in these baseline bands).

### How to read the labels

- **Voice turn** assumes a short reply (~1–3 s audio); GPU clone assumption is ~3 s measured (2.98 s, 2 chunks).
- **Typed text turn** assumes a two-sentence 11–13 s reply (2 chunks).
- **Cold start add-on** is added to the first request after a backend restart/model load, not to every turn.
- **Non-streaming** engines (OmniVoice, Kokoro, Piper, Chatterbox, IndicF5) only produce the first chunk after the first sentence finishes synthesizing. Streaming engines (Pocket TTS Multilingual, Qwen3-TTS, Edge TTS) can start earlier.
- Assumptions include the measured LLM first-token time (~1.7–3.2 s); your local/remote LLM speed varies.

The same panel is available for any detected hardware, so it is the fastest way to see what your own machine should expect before downloading multi-GB weights.

---

## 6. What affects latency (and what does not help)

Biggest factors, in order of observed impact:

1. **Cloning engine and streaming mode.** Non-streaming OmniVoice waits for whole sentences; CPU streaming Pocket TTS delivers a first 80 ms chunk in fractions of a second in direct synthesis (~2–3 s warm first audio for a short turn including orchestration) but trades quality in some languages.
2. **GPU VRAM and model size.** 4 GB cards must offload the OmniVoice tokenizer to CPU and use a fast decoder; larger/faster GPUs are expected to scale better, but only the 4 GB class was measured. The estimator uses conservative VRAM-class bands (0.6 for 8–12 GB, 0.4–0.6 for 12–16 GB, 0.3–0.5 for 16 GB+) and labels them unmeasured.
3. **Reply length.** Two-sentence 11–13 s replies took ~51–56 s complete vs ~32 s for a ~3 s reply on OmniVoice.
4. **Cold model load.** First use can add ~67–100 s for OmniVoice on this host; prewarming starts on session start where the engine supports it, but the first request still pays the load.
5. **LLM provider and network.** First token was ~1.7–3.2 s for the remote provider in these runs; local Ollama speed depends on your GPU/CPU and model quant.
6. **Reference clip, language, and OmniVoice steps.** Reference duration/alignment and language/dialect mapping affect synthesis; a 15–20 s clean clip is a good default. No human evaluation of every language exists here. The opt-in OmniVoice step override can reduce synthesis time at possible quality/similarity cost; default `0` preserves each bundle's quality setting.
7. **VAD, transport, playback.** Smaller factors: `VAD_SILENCE_MS=320` end-of-turn, a single binary WebSocket, `latencyHint: 'interactive'` playback scheduling (+5 ms). Browser/audio-device latency is outside these numbers.

What was considered and skipped or deferred:

- **WebRTC rewrite:** the WebSocket already carries full-duplex binary PCM/JSON; WebRTC adds ICE/TURN/SFU complexity without changing server-side TTS generation latency.
- **Speculative LLM on partial transcripts:** not implemented; would trade accuracy/complexity for a small fraction of total latency compared with TTS.
- **Rust rewrite of Python engines/backend:** no measured material benefit; see [Optimization and lightweightness](optimization.md).
- **Prompt trimming of the imported reference:** stored profiles are never mutated; the automatic prompt-build-time conditioning slice is used for OmniVoice instead (see [Optimization](optimization.md)).

Honest bottom line: **short CPU streaming or remote preset voices can feel usable for some workflows, but local cloned-voice conversation on 4 GB consumer GPUs is slow (tens of seconds per turn).** Use it as an experimental companion for thoughtful messages, narration, and asynchronous replies rather than rapid back-and-forth.

---

## 7. Checking your own hardware

1. Start VoxPilot and open **Settings → Engines** to see the detected tier, statuses, and the **Latency estimate (experimental)** panel.
2. After a turn, open **Settings → Diagnostics** for the last-turn latency waterfall (`STT → Search → LLM TTFT → TTS TTFA`), session audio seconds, and estimated cost.
3. Query the API:

```bash
curl -sS http://127.0.0.1:8000/api/system/hardware \
  -H "Authorization: Bearer $VOXPILOT_ACCESS_TOKEN" | jq '.tier, .latency_estimates'
```

(Omit the header when no access token is configured; `jq` optional.)

4. For a real latency check on your machine, run a cloned-voice turn twice — the first includes cold load, the second is warm — and compare the time to first audio with `Settings → Diagnostics`.

## 8. Verification gaps

- The verification host had **no physical microphone or audio output**; browser voice E2E used a fake test microphone and mock STT. Real microphone capture, real Faster-Whisper inference, real remote STT rescue latency, and audio-device playback latency were not measured end-to-end here.
- Human listener checks of cloned voice similarity/accents were not possible in this environment; evidence is acoustic proxies, routing, WAV validity, and non-silence checks.
- Only one hardware class (12-core AVX2 CPU + 4 GB GTX 1650) was calibrated directly. Other tiers — including 8 GB+ CUDA GPUs — are estimated by documented scaling factors and remain unmeasured.
- No high-end GPU was available to benchmark; the "powerful GPU is much faster" expectation is explicitly a wide, unverified scaled band, not a measured claim.
- The opt-in lower OmniVoice step override was measured for speed in a single-prompt probe but not evaluated by human listeners for voice similarity/quality.
- No macOS/Linux hardware was available to run timing measurements or installers.

## See also

- [Install VoxPilot](install.md)
- [Voice cloning with VoxForge → VoxPilot](voice-cloning-voxforge.md)
- [Optimization and lightweightness](optimization.md)
- Local verification evidence is written under the gitignored `verify/` folder — generated by repository verification runs, not part of the published repository.
