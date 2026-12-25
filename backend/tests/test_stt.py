from __future__ import annotations

import io
import wave

import pytest

from app.services.stt import STTService, STTUnavailableError, Transcript, pcm16_to_wav_bytes


def test_pcm16_to_wav_bytes_produces_valid_mono_16k_wav() -> None:
    pcm = b"\x00\x00" * 1600
    wav_bytes = pcm16_to_wav_bytes(pcm, sample_rate=16000)
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.readframes(wf.getnframes()) == pcm


def test_transcript_uncertainty_gates() -> None:
    clear = Transcript(text="Hello there", avg_logprob=-0.35, no_speech_prob=0.05)
    assert not clear.is_uncertain
    assert not clear.is_empty

    noise = Transcript(text="um", avg_logprob=-0.4, no_speech_prob=0.80)
    assert noise.is_uncertain

    guess = Transcript(text="mumble", avg_logprob=-1.9, no_speech_prob=0.1)
    assert guess.is_uncertain


@pytest.mark.asyncio
async def test_stt_service_fails_loudly_when_engine_missing() -> None:
    stt = STTService(model_name="small", device="cpu", loader=None)
    stt._missing_reason = "faster-whisper is not installed"
    with pytest.raises(STTUnavailableError):
        await stt.transcribe_pcm16(b"\x00\x00" * 1600)
