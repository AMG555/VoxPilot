from __future__ import annotations

from typing import Any

from app.services import hardware as hw


def test_tier_boundaries_all_four_tiers() -> None:
    no_simd = {"avx": False, "avx2": False, "avx512": False, "neon": False}

    minimal = hw.classify_hardware(4, 4096, False, 0, simd=no_simd)
    assert minimal.tier == "tier_1_minimal"
    assert minimal.recommended_clone_tts is None

    neon_tier2 = hw.classify_hardware(
        8, 4096, False, 0, simd={**no_simd, "neon": True}
    )
    assert neon_tier2.tier == "tier_2_standard"

    ram_tier2 = hw.classify_hardware(4, 6144, False, 0, simd=no_simd)
    assert ram_tier2.tier == "tier_2_standard"

    vram_tier3 = hw.classify_hardware(
        8, 8192, True, 4096, gpu_name="GTX 1650", simd=no_simd
    )
    assert vram_tier3.tier == "tier_3_pro"
    assert vram_tier3.stt_device == "cpu"
    assert vram_tier3.tts_device == "cuda"

    ram_tier3 = hw.classify_hardware(8, 12288, False, 0, simd=no_simd)
    assert ram_tier3.tier == "tier_3_pro"
    assert ram_tier3.tts_device == "cpu"

    # 8 GB VRAM + 16 GB RAM needed for Tier 4.
    tier4 = hw.classify_hardware(16, 16384, True, 8192, gpu_name="RTX 4070")
    assert tier4.tier == "tier_4_enterprise"
    assert tier4.tier_label == "Tier 4 Enterprise"
    assert tier4.stt_device == "cuda"
    assert tier4.stt_model == "large-v3-turbo"

    low_ram = hw.classify_hardware(16, 8192, True, 8192)
    assert low_ram.tier == "tier_3_pro"

    apple = hw.classify_hardware(10, 16384, False, 0, mps_available=True)
    assert apple.tier == "tier_4_enterprise"
    assert apple.tts_device == "mps"
    assert apple.accelerators[0]["kind"] == "mps"


def test_nvidia_smi_parsing_and_probe(monkeypatch: Any) -> None:
    class _Proc:
        returncode = 0
        stdout = "RTX 4070, 12288\n"

    monkeypatch.setattr(hw.subprocess, "run", lambda *a, **k: _Proc())
    assert hw._detect_nvidia_smi() == (True, 12288, "RTX 4070")

    def _fail(*a: Any, **k: Any) -> Any:
        raise OSError("missing")

    monkeypatch.setattr(hw.subprocess, "run", _fail)
    assert hw._detect_nvidia_smi() == (False, 0, None)


def test_probe_hardware_assembles_profile(monkeypatch: Any) -> None:
    monkeypatch.setattr(hw, "_detect_ram_mb", lambda: 16384)
    monkeypatch.setattr(hw, "_detect_nvidia_smi", lambda: (True, 8192, "RTX 4070"))
    monkeypatch.setattr(hw, "detect_simd", lambda: {"avx2": True})
    monkeypatch.setattr(hw, "detect_installed_engines", lambda: {"piper": True})
    profile = hw.probe_hardware(probe_gpu=True)
    assert profile.tier == "tier_4_enterprise"
    assert profile.installed_engines == {"piper": True}
    assert profile.simd["avx2"] is True
    assert profile.recommended_tts_engines
