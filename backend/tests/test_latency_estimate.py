from __future__ import annotations

from app.services import hardware as hw

_NO_SIMD = {"avx": False, "avx2": False, "avx512": False, "neon": False}


def _by_id(profile: hw.HardwareProfile) -> dict[str, hw.LatencyEstimate]:
    return {estimate.id: estimate for estimate in profile.latency_estimates}


def test_latency_estimator_matches_measured_gtx1650_reference() -> None:
    profile = hw.classify_hardware(
        cpu_cores=12,
        ram_mb=15789,
        cuda_available=True,
        vram_mb=4096,
        gpu_name="NVIDIA GeForce GTX 1650",
        simd={"avx": True, "avx2": True, "avx512": False, "neon": False},
    )
    estimates = _by_id(profile)
    assert set(estimates) == {"local_clone_gpu", "local_preset_cpu", "edge_preset"}

    clone = estimates["local_clone_gpu"]
    assert clone.basis == "measured_reference"
    assert clone.voice_turn_first_audio_ms.min_ms == 15000
    assert clone.voice_turn_first_audio_ms.max_ms == 19000
    assert clone.voice_turn_complete_ms.max_ms == 36000
    assert clone.text_turn_first_audio_ms.min_ms == 25000
    assert clone.text_turn_complete_ms.max_ms == 59000
    assert clone.cold_start_add_ms.min_ms == 60000
    assert "experimental" in profile.latency_disclaimer.lower()
    assert "not a low-latency" in profile.latency_disclaimer.lower()
    assert "GTX 1650" in profile.latency_disclaimer


def test_latency_estimator_scales_larger_gpu_down_and_cpu_up() -> None:
    tier4 = hw.classify_hardware(
        cpu_cores=16,
        ram_mb=32768,
        cuda_available=True,
        vram_mb=8192,
        gpu_name="RTX 4070",
        simd=_NO_SIMD,
    )
    clone_t4 = _by_id(tier4)["local_clone_gpu"]
    assert clone_t4.basis == "hardware_scaled"
    assert clone_t4.voice_turn_first_audio_ms.max_ms < 19000
    assert clone_t4.text_turn_complete_ms.min_ms < 48000

    tier3_ref = hw.classify_hardware(
        cpu_cores=8,
        ram_mb=16384,
        cuda_available=True,
        vram_mb=6144,
        gpu_name="RTX 2060",
        simd=_NO_SIMD,
    )
    clone_mid = _by_id(tier3_ref)["local_clone_gpu"]
    assert clone_mid.basis == "hardware_scaled"
    assert clone_mid.voice_turn_first_audio_ms.max_ms < 19000

    cpu_only = hw.classify_hardware(
        cpu_cores=2, ram_mb=4096, cuda_available=False, vram_mb=0, simd=_NO_SIMD
    )
    cpu_estimates = _by_id(cpu_only)
    assert set(cpu_estimates) == {"local_clone_cpu", "local_preset_cpu", "edge_preset"}
    assert cpu_estimates["local_clone_cpu"].basis == "hardware_scaled"
    assert cpu_estimates["local_clone_cpu"].voice_turn_first_audio_ms.max_ms > 3200
    assert cpu_estimates["edge_preset"].basis == "network_dependent"
    assert cpu_estimates["edge_preset"].cold_start_add_ms.min_ms == 0


def test_latency_estimator_ranges_are_ordered_and_positive() -> None:
    profiles = [
        hw.classify_hardware(4, 4096, False, 0, simd=_NO_SIMD),
        hw.classify_hardware(8, 8192, False, 0, simd={**_NO_SIMD, "avx2": True}),
        hw.classify_hardware(12, 16384, True, 4096, simd=_NO_SIMD),
        hw.classify_hardware(10, 16384, False, 0, mps_available=True, simd=_NO_SIMD),
    ]
    for profile in profiles:
        assert profile.latency_estimates
        for estimate in profile.latency_estimates:
            for field in (
                estimate.voice_turn_first_audio_ms,
                estimate.voice_turn_complete_ms,
                estimate.text_turn_first_audio_ms,
                estimate.text_turn_complete_ms,
                estimate.cold_start_add_ms,
            ):
                assert 0 <= field.min_ms <= field.max_ms
            assert (
                estimate.voice_turn_complete_ms.max_ms
                >= estimate.voice_turn_first_audio_ms.min_ms
            )
            assert (
                estimate.text_turn_complete_ms.max_ms
                >= estimate.text_turn_first_audio_ms.min_ms
            )
            assert estimate.source_note
            assert estimate.reply_assumption
