# Voice cloning with VoxForge → VoxPilot

VoxPilot is an **experimental** self-hosted voice companion that can speak with cloned voices of yourself or loved ones — including people who are no longer alive. It is built for quiet, personal conversations, not real-time production calling. Expect **seconds to tens of seconds per spoken reply**, and a **minute or more** on the first cold load of a local cloning model. Read [Hardware and latency](hardware-and-latency.md) before planning a conversation.

Voice cloning itself happens only in **VoxForge**, the companion studio:

- VoxForge creates, refines, blends, verifies, and exports voice profiles as portable `.voxpersona` bundles.
- VoxPilot imports those bundles, stores them locally, synthesizes replies and narration on your hardware, and never needs VoxForge running afterward.
- There is **no in-app microphone cloning** in VoxPilot and no runtime dependency on a VoxForge process.

## Consent and care

> Only clone voices you own or have clear permission to use. Cloning someone who has died can be emotionally intense for family and friends; agree together how and when the voice will be used, and be transparent with listeners. Cloned audio can be mistaken for real speech — do not use it to impersonate someone or mislead others.

---

## 1. Prepare a clean reference recording

VoxForge accepts **WAV, MP3, OGG, FLAC, or M4A**. A clean **10–30 second** clip of one person speaking naturally, with minimal noise and no music or other voices, works best.

Practical tips:

- Use one speaker, normal conversational energy, and a quiet room. Avoid heavy reverb, background music, or phone-line compression if you can.
- A 15–20 second clip is a good default. Very long clips slow local cloning and do not automatically improve identity.
- If you have a transcript of the clip, keep it exact; VoxForge can use it for better alignment. Without one, a ready sidecar can transcribe the reference automatically.
- VoxForge's **Auto-Clean** (`POST /v1/voices/clean`, or the Auto-Clean button after uploading a clip in the Voice Lab clone dialog) applies an 80 Hz high-pass filter, head/tail silence trim with padding, and peak normalization. It is **preview-only and non-destructive** — **Apply** swaps in the cleaned WAV and **Restore original** brings back the byte-identical original. The original file is never overwritten.
- Check the clip before cloning with `POST /v1/audio/check` or `POST /v1/voices/assess` in VoxForge if you want a quality assessment first.

---

## 2. Create the voice in VoxForge

VoxForge is a separate project: <https://github.com/AMG555/VoxForge> (AGPL-3.0-only). Install and start it following its README, then open the studio (default `http://localhost:8080`).

![VoxForge Voice Lab](screenshots/voxforge-01-voice-lab.png)

*VoxForge Voice Lab: voice roster, language controls, and the cloning workspace.*

### Clone Profile

1. Open the **Voice Lab** clone dialog and choose the upload tab.
2. Upload your reference audio and pick **Auto-Clean** if you want the preview; click **Apply** only if the cleaned version sounds better.
3. Enter a display **name** (for example `Demo Narrator`), optionally enter a **reference transcript**, and set the **language** (`en-US`, `ml-IN`, or `AUTO`).
4. Click **Clone Profile**.

![VoxForge upload clone dialog](screenshots/voxforge-02-clone-upload.png)

*VoxForge voice cloning studio with an uploaded reference clip, clone name, and diagnostics.*

The API equivalent is `POST /v1/voices/clone` (or the VoxForge MCP `clone_voice` tool) with a name and reference audio (upload, base64, path, or URL via `POST /v1/voices/fetch-url`).

### Neural cloning vs. Tone Match (important)

- **Neural cloning** requires a **ready, cloning-capable Python neural sidecar** running for VoxForge (`scripts/neural_sidecar.py`). This is what you want for an actual voice clone. If no sidecar is ready, clone requests **fail closed** — VoxForge does not silently downgrade.
- **Non-neural Tone Match** runs only if you explicitly pass **`allow_tone_match: true`**. It executes VoxForge's Rust DSP chain (prosody transfer, formant morph, warmth, micro-tremor, de-esser, leveler, limiter, mastering, breath, loudness normalization) over a base voice synthesized through the **Edge TTS cloud relay**. That sends text over the network and is **not neural voice cloning** — treat it as a fallback sound-alike, not as a faithful clone.
- Restricted sidecar backends may require explicit `acknowledge_license` before starting.
- Local synthesis engines own their licenses. In VoxPilot, OmniVoice weights are CC-BY-NC (non-commercial) and require explicit acknowledgment; IndicF5 and legacy Pocket TTS cloning weights are gated upstream.

### Optional refinement

Once a profile exists, VoxForge can refine, compare, blend, and verify profiles:

- `POST /v1/voices/profiles/{id}/refine` — add more clean samples (needs a ready sidecar for neural refinement).
- `POST /v1/voices/profiles/compare` — compare two profiles.
- `POST /v1/voices/profiles/blend` — blend profiles.
- `POST /v1/voices/verify` — verify a profile.

You do not need these steps for a basic clone. Do them in VoxForge before export; VoxPilot imports the finished bundle.

---

## 3. Export the `.voxpersona` bundle

In VoxForge's Voice Lab, select the profile and click **Export Persona**. The file downloads with a `.voxpersona` extension (a JSON bundle). The API equivalent is:

```bash
curl -sS "http://localhost:8080/v1/voices/profiles/<profile-id>/export" \
  -o my-voice.voxpersona
```

This is the documented export route for cloned profiles. VoxForge also exposes `GET /v1/voices/{id}/export` for stored voice profiles; both routes return an embedded `PersonaBundle`.

![VoxForge export persona](screenshots/voxforge-03-export-persona.png)

*VoxForge Voice Lab after clicking Export Persona — the browser downloads a `.voxpersona` bundle.*

The bundle is self-contained JSON containing the profile metadata, prosody defaults, acoustic embedding (512-D handcrafted feature vector), and **inline** reference audio. VoxPilot accepts:

- The canonical nested VoxForge `PersonaBundle` envelope (`format_version`, `profile`, `prosody_defaults`, `avatar_base64`), and
- The legacy flat profile shape.

VoxPilot **rejects** path-only bundles (the audio must be inline for portability) and unsupported `format_version` values (VoxPilot supports format version `1`). Uploads are capped at **25 MB**; oversized uploads return HTTP 413. Additional reference samples (up to 8) are preserved when present.

> **Privacy note:** the bundle contains a recording of the person's voice. Treat it like any other sensitive personal file.

---

## 4. Import into VoxPilot

Start VoxPilot (see [Install VoxPilot](install.md)), open **Voice Library** from the voice chip in the bottom-left of the UI, and drop your `.voxpersona` file into the import area — or click **Choose .voxpersona file**.

![VoxPilot Voice Library](screenshots/voxpilot-02-voice-library.png)

*VoxPilot Voice Library with the `.voxpersona` drop zone, Text to Speech Studio, and built-in presets.*

The API equivalent:

```bash
curl -X POST http://127.0.0.1:8000/api/voices/import \
  -H "Authorization: Bearer $VOXPILOT_ACCESS_TOKEN" \
  -F "file=@my-voice.voxpersona"
```

Omit the `Authorization` header if `VOXPILOT_ACCESS_TOKEN` is empty (local default). The endpoint also accepts a raw JSON body.

What VoxPilot does on import:

- Stores the voice under `<data_dir>/voices/<id>/` (default `backend/data/voices/<id>/ref.wav`) and normalizes the reference audio to 16-bit PCM WAV. A bad secondary sample aborts before anything is written.
- Keeps metadata, prosody defaults, embedding, reference transcript, and any additional reference WAVs.
- Computes which clone engines are compatible with the profile language and which are actually available on this machine.
- Returns the profile with `ready`, `compatible_engines`, `available_engines`, and `fallback_only`.

![VoxPilot cloned voices](screenshots/voxpilot-03-cloned-voices.png)

*Imported cloned voice shown under **Cloned Voices**.*

### "Clone ready" vs. "Fallback only"

| Badge | Meaning |
| --- | --- |
| **Clone ready** | At least one compatible cloning engine is installed and ready, and the voice has a reference WAV. Chat/Studio can route the cloned voice locally. |
| **Fallback only** | No compatible/ready clone engine is available. Chat/Studio either falls back to a language/gender-matched preset and shows a warning, or blocks if fallback mode is `strict`. |

If a voice shows **Fallback only**, open **Settings → Engines** and check the status of compatible engines (`missing_package`, `weights_missing`, `not_supported`, `restricted_ack_required`, `remote_disabled`), their languages, license, and size. Cloning engines are opt-in — see [Enable cloning engines](install.md#enable-cloning-engines). VoxPilot never downloads model weights automatically.

You can now close VoxForge. VoxPilot has no runtime dependency on it.

---

## 5. Use the cloned voice

### Chat and Voice Call

Select the imported voice from the top bar or Voice Library, then:

- Type a message with **Read aloud** enabled (the speaker toggle near the composer), or
- Open **Voice Call** for microphone conversation.

![VoxPilot chat with cloned voice](screenshots/voxpilot-05-chat.png)

*A chat reply spoken with the imported `tstclone222` cloned voice (OmniVoice, Malayalam) — note the honest test-environment footer showing the active model/search/speech route.*

How routing works on each turn:

1. The language resolver picks one target language: explicit language pill (`Auto` or a BCP-47 tag such as `ml-IN`) → STT language for voice turns (probability ≥ 0.5, not `und`) → typed script hint → conversation's `last_language` → default `en-US`. The language chip shows `{tag} · {source}`.
2. The TTS capability router prefers a compatible local **clone** engine for imported voices. Clone priority depends on language and hardware tier (for example IndicF5 → OmniVoice for Malayalam; Chatterbox Multilingual → OmniVoice for Arabic; Qwen3-TTS on supported languages; Chatterbox Nano/Pocket on CPU English).
3. If no clone engine is ready, the router falls back to a matching local preset (for example Piper `ml_IN-arjun-medium` for Malayalam), then Edge TTS if enabled, then a configured remote TTS endpoint. Every fallback emits a `voice_route` event before audio and renders a visible **Fallback voice** badge with the requested/resolved voice, language, and reason.
4. **`VOICE_FALLBACK_MODE=strict`** (or **Strict** in Settings → Speech & Language) refuses substitution and returns `VOICE_FALLBACK_BLOCKED` instead.
5. Spoken-style guidance prefers natural conversational forms for 69 language/dialect tags. For example, Malayalam uses everyday spoken Kerala forms rather than literary wording; `es-ES`/`fr-FR`/`de-DE` default to polite `usted`/`vous`/`Sie`; Hebrew replies avoid Latin letters; `zh-HK`/`yue-HK` use colloquial Cantonese; `ar-SA` uses warm simplified Modern Standard Arabic and forbids switching to Egyptian/Levantine/Gulf colloquial. Non-default-language and voice-mode reminders are appended in-flight to the latest user message only, so stored history stays clean.
6. OmniVoice dialect mapping covers regional Arabic variants (`ar-EG → arz`, Gulf → `afb`, `ar-OM → acx`, Levant → `apc`, `ar-MA/EH → ary`, `ar-DZ → arq`, `ar-TN → aeb`, `ar-LY → ayl`, `ar-SD → apd`, `ar-IQ → acm`), `zh-HK`/`yue-HK → yue`, and English regional accent instructions only for explicit tags such as `en-IN`, `en-GB`, `en-AU`, `en-CA` (`en-US` is omitted so the clone's own accent is not overridden).

### Speech Studio (arbitrary text and WAV export)

Open **Voice Library** and scroll to **Text to Speech Studio**:

- Select the imported voice in the roster.
- Type or paste up to **4000 characters** of narration, a script line, or a message.
- Optionally choose a **Synthesis language** (defaults to the voice language) and a **speech rate** from **0.75× to 1.5×**.
- Click **Generate speech**. The result card shows **Cloned voice / Preset voice / Fallback voice**, engine, language, audio duration, and **On-device synthesis** or **Sent to network provider**.
- Use **Play** or **Download WAV**.

![VoxPilot Speech Studio](screenshots/voxpilot-04-tts-studio.png)

*Speech Studio result: a Malayalam narration clip generated with the imported clone via OmniVoice, marked **Cloned voice · omnivoice · ml-IN · On-device synthesis**, with Play and Download WAV.*

Local clone requests are serialized per engine so concurrent chat and Studio calls do not race weights or exhaust 4 GB VRAM. As with chat, a cloned voice request that falls back shows the fallback voice and reason explicitly.

### REST API: `POST /api/tts`

```bash
curl -X POST http://127.0.0.1:8000/api/tts \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $VOXPILOT_ACCESS_TOKEN" \
  --data '{"text":"നമസ്കാരം, ഇത് ഒരു നറേഷൻ ആണ്.","voice_id":"<profile-id>","language":"ml-IN","rate":1.0}' \
  --output narration.wav -D -
```

- Request fields: `text` (required, ≤ 4000 characters), `voice_id` (defaults to runtime default voice), `language` (defaults to the voice language; BCP-47 tag), `rate` (`0.75–1.5`, default `1.0`), `format` (`"wav"` only).
- Response: mono 16-bit PCM WAV (`audio/wav`, `Cache-Control: no-store`). Response headers include `X-VoxPilot-Requested-Voice`, `X-VoxPilot-Resolved-Voice`, `X-VoxPilot-Engine`, `X-VoxPilot-Voice-Mode`, `X-VoxPilot-Language`, `X-VoxPilot-Uses-Network`, `X-VoxPilot-Audio-Seconds`, and `X-VoxPilot-Fallback-Reason` when fallback audio was generated.
- Structured errors: `VOICE_NOT_FOUND` (404), validation (422), and `VOICE_FALLBACK_BLOCKED` / `TTS_UNAVAILABLE` / `TTS_SYNTHESIS_FAILED` / `TTS_EMPTY_AUDIO` (503).
- Omit `Authorization` when `VOXPILOT_ACCESS_TOKEN` is empty (local default). Upstream engines that require a sample rate other than 24 kHz are resampled for the response. The same clone consent, routing, strict-mode, and fallback rules apply as in chat.

---

## 6. Privacy boundaries

- **Reference audio stays local.** `.voxpersona` files and extracted reference WAVs are stored under your data directory. They are **never sent** to Edge TTS, an OpenAI-compatible remote TTS endpoint, or the LLM.
- **Edge TTS cannot clone.** It is an optional preset provider with 312 bundled voices across 142 locales. It is disabled by default and requires an explicit consent toggle; the UI states that text leaves the host and that it cannot clone voices. Some locales have no Edge voice (for example `pa-IN`), and upstream voice stalls/timeouts are surfaced as notices rather than silence.
- **Remote TTS is off by default.** When you explicitly enable an OpenAI-compatible TTS endpoint in Settings → Speech & Language, it is preset/fallback only and never receives cloning requests.
- **Remote STT rescue is off by default.** When enabled, only uncertain, empty, or unavailable local transcripts above the minimum audio duration are sent to the configured transcription endpoint; confident local transcripts stay local. Failures keep the local transcript when available and emit a notice.
- **LLM text:** if your LLM provider is remote, the conversation text goes to that provider as usual. Imported voice audio does not. If you use a local LLM (for example Ollama), both text and speech can stay on your machine.
- **Keys stay server-side.** LLM, remote STT, and remote TTS API keys are encrypted in SQLite and never returned by the API or bundled into the frontend. See [SECURITY.md](../SECURITY.md).

---

## 7. Quality, speed, and honest limits

- **Local cloning is slow on consumer hardware.** On a 4 GB GTX 1650 reference host, OmniVoice (`num_step=24`, fp32 fast decoder) took about **16.4 s to first audio / 32.2 s complete** for a ~3 s spoken reply, **27–31 s first audio / 51.5–56.6 s complete** for 11–13 s replies, and **~67–100 s cold load**. Short Malayalam `ശരി` measured ~9.2 s first audio / ~10.1 s complete warm. A 17-turn voice call averaged ~29–41 s per turn. This is **not** low-latency conversation; see [Hardware and latency](hardware-and-latency.md). Faster CUDA GPUs are expected to help substantially, but VoxPilot only has wide **unmeasured** VRAM-class estimates for 8 GB+ cards. **Settings → Speech & Language → OmniVoice Clone Speed** can lower denoising steps (default `0` keeps the bundle's 24) for roughly proportional warm-synthesis speedup at possible similarity/prosody quality cost — not listener-validated.
- **CPU streaming is much faster but quality varies.** Pocket TTS Multilingual streams on CPU (~0.3–0.5 s to first 80 ms chunk; ~2.0 s warm for 3.2 s of audio; ~16.9 s cold), but its upstream model card documents weak Malayalam quality and a listener check reported the Malayalam output did not match the imported clone. VoxPilot routes `ml-IN` clones to OmniVoice (or IndicF5) by default; Pocket remains selectable explicitly.
- **Automated verification vs. human listening.** Automated checks confirm routing, WAV/PCM validity, headers, and that audio is generated. Perceived voice similarity depends on the reference clip, engine, weights, language, and hardware; no human listener evaluation of every language/engine combination is included here.
- **Gated or restricted engines.** OmniVoice weights are CC-BY-NC (non-commercial) and require explicit acknowledgment before install or routing. IndicF5 and legacy Pocket TTS cloning weights are gated on Hugging Face and require manual acceptance/authentication. VoxPilot does not redistribute weights.
- **Not every language has a local clone engine.** If your language is unsupported by installed clone engines, VoxPilot falls back visibly (or blocks in strict mode). Edge TTS presets cover many locales but are not clones.
- **OmniVoice needs CUDA.** Practical OmniVoice use requires a CUDA GPU with 4 GB+ VRAM (the audio tokenizer offloads to CPU on 4 GB cards). CPU OmniVoice synthesis was unusable in testing.

---

## 8. Troubleshooting

| Symptom | Fix |
| --- | --- |
| Import fails with `INVALID_VOXPERSONA` | Export a fresh `.voxpersona` bundle from VoxForge. Make sure the JSON is canonical/legacy inline-audio form, `format_version` is `1`, and the file is not over 25 MB. Path-only bundles are rejected by design. |
| Import fails with HTTP 413 | Bundle exceeds the 25 MB upload limit. Use a shorter reference clip (10–30 s recommended) and re-export. |
| Voice shows **Fallback only** | No compatible clone engine is installed/ready. Open **Settings → Engines**, inspect status/languages/license/size, install the missing Python package/weights, and acknowledge any restricted license (OmniVoice). Check the voice's language matches the engine. |
| Studio says **Fallback voice** | The requested clone engine was unavailable or not compatible; the card names the fallback voice and reason. Install a compatible clone engine, check **Settings → Engines**, or set fallback mode to `strict` if you would rather fail than substitute. |
| First generation takes ~1 minute | Local cloning models load lazily on first use. Cold load was measured at ~67–100 s on the reference 4 GB GTX 1650. Prewarm starts on session start where supported, but the first request still waits for weights. |
| Generation is very slow / out of memory | Local clone TTS is the bottleneck. Close other GPU apps, use shorter replies, try a lighter streaming CPU engine (Pocket TTS Multilingual) where quality is acceptable, or use a larger CUDA GPU. Tier 3 keeps STT on CPU so clone TTS fits in 4 GB VRAM — do not move STT to CUDA on 4 GB cards. |
| OmniVoice says restricted acknowledgment required | Acknowledge the CC-BY-NC weights in **Settings → Engines** before installing or routing. OmniVoice is non-commercial; review the license before use. |
| IndicF5 / Pocket TTS clone shows manual instructions | Their weights are gated upstream. Accept the model terms on Hugging Face, authenticate (`huggingface-cli login`), and follow the engine card's instructions. VoxPilot never bypasses gating. |
| Voice Call microphone blocked on phone | Browsers require HTTPS for `getUserMedia` outside `localhost`. Use the Docker Compose Caddy setup or `tailscale serve https / http://127.0.0.1:8000`. |
| No audio for a locale | Check engine language support and notices. Edge TTS has no voice for some locales (for example `pa-IN`) and returns `TTS_UNAVAILABLE`. Local clone engines have their own language lists. |

## See also

- [Install VoxPilot](install.md)
- [Hardware and latency](hardware-and-latency.md)
- [Optimization and lightweightness](optimization.md)
- [SECURITY.md](../SECURITY.md)
- [SPEC.md](../SPEC.md) / [SPEC-V2.md](../SPEC-V2.md) / [SPEC-V3.md](../SPEC-V3.md)
