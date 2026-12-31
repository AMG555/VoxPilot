from __future__ import annotations

from app.services import hardware as hw

_NO_SIMD = {"avx": False, "avx2": False, "avx512": False, "neon": False}


def _clone_gpu(vram_mb: int) -> hw.LatencyEstimate:
    profile = hw.classify_hardware(
        cpu_cores=16,
        ram_mb=32768,
        cuda_available=True,
        vram_mb=vram_mb,
        gpu_name=f"CUDA {vram_mb}",
        simd=_NO_SIMD,
    )
    return {item.id: item for item in profile.latency_estimates}["local_clone_gpu"]


def test_high_vram_gpu_estimates_are_wide_unmeasured_scaled_bands() -> None:
    small = _clone_gpu(4096)
    mid = _clone_gpu(8192)
    large = _clone_gpu(12288)
    huge = _clone_gpu(16384)

    assert small.basis == "measured_reference"
    assert "measured on" in small.engine_reference
    for estimate in (mid, large, huge):
        assert estimate.basis == "hardware_scaled"
        assert "unmeasured" in estimate.engine_reference
        assert "hardware-scaled" in estimate.label
        assert estimate.voice_turn_first_audio_ms.max_ms < small.voice_turn_first_audio_ms.max_ms

    # The 16 GB+ class uses a wider band (minimum and maximum factors differ),
    # clearly distinguishing it from the tighter 8-12 GB band.
    assert huge.voice_turn_first_audio_ms.min_ms < mid.voice_turn_first_audio_ms.min_ms
    assert huge.voice_turn_first_audio_ms.max_ms < mid.voice_turn_first_audio_ms.max_ms
    assert (
        huge.voice_turn_complete_ms.max_ms
        - huge.voice_turn_complete_ms.min_ms
        > mid.voice_turn_complete_ms.max_ms - mid.voice_turn_complete_ms.min_ms
    )
    assert huge.voice_turn_first_audio_ms.max_ms >= huge.voice_turn_first_audio_ms.min_ms
    # Even the scaled 16 GB+ band stays honest: a ~3 s reply is not promised
    # instant, and the source note disclaims real-time performance.
    assert huge.voice_turn_first_audio_ms.min_ms >= 4000
    assert "not a compute benchmark" in huge.source_note
    assert "Opt-in fewer OmniVoice steps" in huge.source_note


def test_disclaimer_mentions_opt_in_steps_and_unmeasured_fast_gpus() -> None:
    profile = hw.classify_hardware(
        cpu_cores=12,
        ram_mb=16384,
        cuda_available=True,
        vram_mb=4096,
        simd=_NO_SIMD,
    )
    text = profile.latency_disclaimer
    assert "opt-in lower OmniVoice step count" in text
    assert "Higher-end CUDA GPUs" in text
    assert "not been" in text and "benchmarked" in text
    assert "unverified" in text
