from __future__ import annotations

import math
import struct

from app.services.vad import FRAME_SAMPLES, SAMPLE_RATE, VoiceActivityDetector


def _silence_frame(amplitude: int = 20) -> bytes:
    return struct.pack(f"<{FRAME_SAMPLES}h", *([amplitude] * FRAME_SAMPLES))


def _speech_frame(amplitude: int = 12000, freq_hz: float = 240.0) -> bytes:
    samples = [
        int(amplitude * math.sin(2.0 * math.pi * freq_hz * i / SAMPLE_RATE))
        for i in range(FRAME_SAMPLES)
    ]
    return struct.pack(f"<{FRAME_SAMPLES}h", *samples)


def test_vad_preserves_preroll_and_emits_utterance() -> None:
    vad = VoiceActivityDetector(
        threshold=0.5,
        barge_threshold=0.75,
        silence_ms=320,
        preroll_ms=320,
        use_silero=False,
    )
    speech = _speech_frame()
    quiet = _silence_frame()

    # Feed 12 quiet frames (~384 ms) so pre-roll ring buffer fills.
    for _ in range(12):
        events = vad.process_frame(quiet, assistant_speaking=False)
        assert events == []

    # Feed 6 speech frames (~192 ms) -> speech_start should emit.
    saw_start = False
    for _ in range(6):
        events = vad.process_frame(speech, assistant_speaking=False)
        if any(ev.kind == "speech_start" for ev in events):
            saw_start = True
    assert saw_start

    # Feed 12 quiet frames (~384 ms > 320 ms silence_ms) -> speech_end emits utterance.
    ended = []
    for _ in range(12):
        ended.extend(vad.process_frame(quiet, assistant_speaking=False))

    end_events = [ev for ev in ended if ev.kind == "speech_end"]
    assert len(end_events) == 1
    pcm = end_events[0].pcm16
    # Pre-roll (10 frames) + 6 speech frames + silence tail (>= 16 frames * 1024 bytes).
    assert len(pcm) >= 16 * FRAME_SAMPLES * 2


def test_vad_barge_in_ignores_brief_spike_and_triggers_on_sustained_voice() -> None:
    vad = VoiceActivityDetector(
        threshold=0.5,
        barge_threshold=0.75,
        silence_ms=320,
        preroll_ms=320,
        use_silero=False,
    )
    speech = _speech_frame(amplitude=18000)
    quiet = _silence_frame()

    # 2 loud frames during assistant speaking -> treated as transient echo/cough.
    for _ in range(2):
        events = vad.process_frame(speech, assistant_speaking=True)
        assert not any(ev.kind == "barge_in" for ev in events)

    # Reset with quiet frame.
    vad.process_frame(quiet, assistant_speaking=True)

    # 6+ sustained loud frames -> barge_in triggers.
    barge_events = []
    for _ in range(7):
        barge_events.extend(vad.process_frame(speech, assistant_speaking=True))

    assert any(ev.kind == "barge_in" for ev in barge_events)


def test_vad_default_silence_tail_is_fast() -> None:
    vad = VoiceActivityDetector(use_silero=False)
    speech = _speech_frame()
    quiet = _silence_frame()
    for _ in range(4):
        vad.process_frame(speech, assistant_speaking=False)
    ended = []
    # 420 ms default silence tail -> 14 frames (448 ms).
    for _ in range(14):
        ended.extend(vad.process_frame(quiet, assistant_speaking=False))
    assert any(ev.kind == "speech_end" for ev in ended)
