from __future__ import annotations

import ctypes
import importlib.util
import os
import platform
import subprocess
from typing import Any, Literal

from pydantic import BaseModel, Field

HardwareTier = Literal[
    "tier_1_minimal", "tier_2_standard", "tier_3_pro", "tier_4_enterprise"
]
ComputeDevice = Literal["cpu", "cuda", "mps"]
LatencyBasis = Literal["measured_reference", "hardware_scaled", "network_dependent"]

LATENCY_DISCLAIMER = (
    "Experimental estimates, not guarantees. VoxPilot is an experimental voice "
    "companion, not a low-latency real-time product: local cloned speech can take "
    "seconds to tens of seconds per sentence, and models can take a minute or more "
    "to load cold. Ranges are derived from limited measurements on a 4 GB GTX 1650 "
    "host and scaled roughly for this hardware. Faster paths are CPU-streaming or "
    "Edge preset voices, and an opt-in lower OmniVoice step count trades possible "
    "quality loss for speed. Higher-end CUDA GPUs (8 GB+, especially 12-16 GB+ "
    "tensor-core cards) are expected to be substantially faster but have not been "
    "benchmarked here, so their ranges stay wide and unverified. Reply length, "
    "language, LLM provider, network conditions, and background load can change "
    "results substantially."
)

TIER_LABELS: dict[HardwareTier, str] = {
    "tier_1_minimal": "Tier 1 Minimal",
    "tier_2_standard": "Tier 2 Standard",
    "tier_3_pro": "Tier 3 Pro",
    "tier_4_enterprise": "Tier 4 Enterprise",
}

TIER_RECOMMENDED_ENGINES: dict[HardwareTier, list[str]] = {
    "tier_1_minimal": ["piper", "edge-tts"],
    "tier_2_standard": ["piper", "pocket-tts", "kokoro", "edge-tts"],
    "tier_3_pro": ["kokoro", "piper", "pocket-tts", "edge-tts"],
    "tier_4_enterprise": ["qwen3-tts", "kokoro", "piper", "edge-tts"],
}

TIER_RECOMMENDED_CLONE: dict[HardwareTier, str | None] = {
    "tier_1_minimal": None,
    "tier_2_standard": "chatterbox-nano",
    "tier_3_pro": "qwen3-tts",
    "tier_4_enterprise": "qwen3-tts",
}


class LatencyRange(BaseModel):
    """Rough inclusive millisecond range for one latency stage."""

    min_ms: int
    max_ms: int


class LatencyEstimate(BaseModel):
    """Honest, hardware-derived latency ranges for one speech category."""

    id: str
    label: str
    engine_reference: str
    basis: LatencyBasis
    reply_assumption: str
    voice_turn_first_audio_ms: LatencyRange
    voice_turn_complete_ms: LatencyRange
    text_turn_first_audio_ms: LatencyRange
    text_turn_complete_ms: LatencyRange
    cold_start_add_ms: LatencyRange
    source_note: str


class HardwareProfile(BaseModel):
    """Detected compute tier and recommended local STT/TTS placement."""

    tier: HardwareTier
    tier_label: str = "Tier 1 Minimal"
    cpu_cores: int
    ram_mb: int
    cuda_available: bool
    mps_available: bool
    vram_mb: int
    gpu_name: str | None = None
    stt_device: ComputeDevice
    stt_model: str
    tts_device: ComputeDevice
    recommended_clone_tts: str | None = None
    recommended_preset_tts: str
    recommended_tts_engines: list[str] = Field(default_factory=list)
    speech_cost_per_min_usd: float = 0.0
    installed_engines: dict[str, bool] = Field(default_factory=dict)
    simd: dict[str, bool] = Field(default_factory=dict)
    accelerators: list[dict[str, Any]] = Field(default_factory=list)
    latency_disclaimer: str = LATENCY_DISCLAIMER
    latency_estimates: list[LatencyEstimate] = Field(default_factory=list)


def _scale_range(
    min_ms: int,
    max_ms: int,
    factor: float,
    step: int = 100,
    *,
    max_factor: float | None = None,
) -> LatencyRange:
    def _round(value: float) -> int:
        return max(step, int(round(value / step) * step))

    upper_factor = factor if max_factor is None else max(factor, max_factor)
    low = _round(min_ms * factor)
    high = _round(max_ms * upper_factor)
    return LatencyRange(min_ms=low, max_ms=max(high, low))


# Warm OmniVoice clone reference on the calibrated host (GTX 1650, 4 GB VRAM,
# fp32 fast decoder, num_step=24). Ranges widen the measured points slightly.
_OMNI_VOICE_FIRST = (15000, 19000)
_OMNI_VOICE_COMPLETE = (29000, 36000)
_OMNI_TEXT_FIRST = (25000, 33000)
_OMNI_TEXT_COMPLETE = (48000, 59000)
_OMNI_COLD_ADD = (60000, 100000)

# Warm Pocket TTS multilingual CPU reference (12 logical cores, AVX2). The
# 0.96 s reply measured 2.25 s first audio / 3.22 s complete; endpoint
# synthesis measured ~2.0 s for 3.2 s of audio; cold start measured 16.9 s.
_CPU_FIRST = (2000, 3200)
_CPU_VOICE_COMPLETE = (3000, 5000)
_CPU_TEXT_FIRST = (2000, 3800)
_CPU_TEXT_COMPLETE = (9000, 15000)
_CPU_COLD_ADD = (12000, 22000)

# Edge TTS reference with real LLM replies: live voice turn 3.5 s first audio;
# five-prompt medians 2.53 s first audio / 5.23 s complete; upstream network
# stalls/timeouts up to ~15 s were observed.
_EDGE_VOICE_FIRST = (1500, 4500)
_EDGE_VOICE_COMPLETE = (4000, 8500)
_EDGE_TEXT_FIRST = (1800, 4800)
_EDGE_TEXT_COMPLETE = (7000, 14000)
_EDGE_COLD_ADD = (0, 1000)


def estimate_latency(
    *,
    cpu_cores: int,
    ram_mb: int,
    cuda_available: bool,
    mps_available: bool,
    vram_mb: int,
    simd: dict[str, bool],
) -> list[LatencyEstimate]:
    """Build rough latency ranges from detected hardware and measured references.

    The calibrated anchor is the Tier 3 Pro CUDA path on a 4 GB GTX 1650.
    Other hardware is scaled conservatively and labeled as an estimate; the
    returned notes always state the reference and caveats.
    """
    cpu_has_simd = bool(simd.get("avx2") or simd.get("neon"))
    clone_factor_min = 1.0
    clone_factor_max = 1.0
    clone_basis: LatencyBasis = "measured_reference"
    clone_reference = (
        "OmniVoice clone (24 steps, fp32 fast decoder) measured on "
        "GTX 1650 4 GB; this host matches that hardware class"
    )
    clone_source_extra = (
        " Opt-in fewer OmniVoice steps in Settings > Speech & Language reduce "
        "synthesis time roughly in proportion to the step count (possible quality loss)."
    )

    if cuda_available and vram_mb >= 16384:
        clone_factor_min, clone_factor_max = 0.3, 0.5
        clone_basis = "hardware_scaled"
        clone_reference = (
            "OmniVoice clone (24 steps) scaled widely from GTX 1650 4 GB "
            "reference for 16 GB+ CUDA (unmeasured)"
        )
        clone_source_extra = (
            " 16 GB+ CUDA is an unmeasured VRAM capacity class, not a compute "
            "benchmark: range is intentionally wide. High-end tensor-core GPUs "
            "may be much faster than this range, while lower-tier 16 GB cards "
            "may be slower; VRAM size alone does not determine speed. Opt-in "
            "fewer OmniVoice steps can trade possible quality loss for speed."
        )
    elif cuda_available and vram_mb >= 12288:
        clone_factor_min, clone_factor_max = 0.4, 0.6
        clone_basis = "hardware_scaled"
        clone_reference = (
            "OmniVoice clone (24 steps) scaled from GTX 1650 4 GB reference "
            "for 12-16 GB CUDA (unmeasured)"
        )
        clone_source_extra = (
            " 12-16 GB CUDA is an unmeasured VRAM capacity class, not a compute "
            "benchmark: range is wide. High-end tensor-core GPUs in this class "
            "may be substantially faster, while lower-tier cards may be slower. "
            "Opt-in fewer OmniVoice steps can trade possible quality loss for speed."
        )
    elif cuda_available and vram_mb >= 8192:
        clone_factor_min = clone_factor_max = 0.6
        clone_basis = "hardware_scaled"
        clone_reference = (
            "OmniVoice clone (24 steps) scaled from GTX 1650 4 GB reference "
            "for 8-12 GB CUDA (unmeasured)"
        )
        clone_source_extra = (
            " 8 GB+ CUDA is scaled, not measured: 12-16 GB+ high-end cards may "
            "be substantially faster than this conservative range, depending on "
            "GPU compute. Opt-in fewer OmniVoice steps can trade possible quality "
            "loss for speed."
        )
    elif cuda_available and vram_mb >= 4096:
        clone_factor_min = clone_factor_max = 1.0 if vram_mb < 6144 else 0.8
        clone_basis = "measured_reference" if vram_mb < 6144 else "hardware_scaled"
        if clone_basis == "measured_reference":
            clone_reference = (
                "OmniVoice clone (24 steps, fp32 fast decoder) measured on "
                "GTX 1650 4 GB; this host matches that hardware class"
            )
        else:
            clone_reference = (
                "OmniVoice clone scaled from GTX 1650 4 GB reference for "
                "6-8 GB CUDA"
            )
    elif cuda_available:
        clone_factor_min = clone_factor_max = 1.6
        clone_basis = "hardware_scaled"
        clone_reference = (
            "OmniVoice clone scaled up from GTX 1650 4 GB reference for "
            "sub-4 GB CUDA (may be unsupported)"
        )
    elif mps_available:
        clone_factor_min = clone_factor_max = 0.85 if ram_mb >= 16384 else 1.1
        clone_basis = "hardware_scaled"
        clone_reference = (
            "OmniVoice clone scaled from GTX 1650 4 GB reference for Apple "
            "Silicon unified memory (not directly measured)"
        )
    else:
        if cpu_cores >= 8 and cpu_has_simd:
            cpu_factor = 1.0
        elif cpu_cores >= 4:
            cpu_factor = 1.2
        else:
            cpu_factor = 1.6
        cold_scale = cpu_factor
        return [
            LatencyEstimate(
                id="local_clone_cpu",
                label="Local cloned voice (CPU streaming reference)",
                engine_reference=(
                    "Pocket TTS multilingual clone measured on a 12-core AVX2 CPU; "
                    "GPU-only clone engines such as OmniVoice are not recommended without a GPU"
                ),
                basis="measured_reference" if cpu_factor == 1.0 else "hardware_scaled",
                reply_assumption=(
                    "Voice turn: short reply (~1-3 s audio). Text turn: two-sentence "
                    "reply (~11-13 s audio). Includes measured LLM first-token time "
                    "(~1.7-3.2 s); local LLM speed varies."
                ),
                voice_turn_first_audio_ms=_scale_range(*_CPU_FIRST, cpu_factor),
                voice_turn_complete_ms=_scale_range(*_CPU_VOICE_COMPLETE, cpu_factor),
                text_turn_first_audio_ms=_scale_range(*_CPU_TEXT_FIRST, cpu_factor),
                text_turn_complete_ms=_scale_range(*_CPU_TEXT_COMPLETE, cpu_factor),
                cold_start_add_ms=_scale_range(*_CPU_COLD_ADD, cold_scale),
                source_note=(
                    "CPU streaming: 0.96 s reply measured 2.25 s first audio / 3.22 s "
                    "complete; streaming first chunk 0.28-0.48 s after text; cold "
                    "start 16.9 s. Upstream community model has a documented "
                    "Malayalam quality caveat; no human listener check was possible here."
                ),
            ),
            LatencyEstimate(
                id="local_preset_cpu",
                label="Local preset / CPU streaming voice",
                engine_reference=(
                    "Pocket TTS multilingual measured on a 12-core AVX2 CPU "
                    "(Kokoro/Piper are lighter but were not timed on this host)"
                ),
                basis="measured_reference" if cpu_factor == 1.0 else "hardware_scaled",
                reply_assumption=(
                    "Voice turn: short reply (~1-3 s audio). Text turn: two-sentence "
                    "reply (~11-13 s audio). Includes measured LLM first-token time; "
                    "local LLM speed varies."
                ),
                voice_turn_first_audio_ms=_scale_range(*_CPU_FIRST, cpu_factor),
                voice_turn_complete_ms=_scale_range(*_CPU_VOICE_COMPLETE, cpu_factor),
                text_turn_first_audio_ms=_scale_range(*_CPU_TEXT_FIRST, cpu_factor),
                text_turn_complete_ms=_scale_range(*_CPU_TEXT_COMPLETE, cpu_factor),
                cold_start_add_ms=_scale_range(*_CPU_COLD_ADD, cold_scale),
                source_note=(
                    "Warm streaming synthesis measured ~2.0 s for 3.2 s of audio, "
                    "~0.3-0.5 s to first 80 ms chunk; cold start 16.9 s."
                ),
            ),
            LatencyEstimate(
                id="edge_preset",
                label="Edge TTS preset (optional, network)",
                engine_reference="Edge TTS neural preset via network (never cloning)",
                basis="network_dependent",
                reply_assumption=(
                    "Voice turn: short reply (~1-3 s audio). Text turn: two-sentence "
                    "reply (~11-13 s audio). Includes measured LLM first-token time; "
                    "provider and network latency dominate."
                ),
                voice_turn_first_audio_ms=LatencyRange(
                    min_ms=_EDGE_VOICE_FIRST[0], max_ms=_EDGE_VOICE_FIRST[1]
                ),
                voice_turn_complete_ms=LatencyRange(
                    min_ms=_EDGE_VOICE_COMPLETE[0], max_ms=_EDGE_VOICE_COMPLETE[1]
                ),
                text_turn_first_audio_ms=LatencyRange(
                    min_ms=_EDGE_TEXT_FIRST[0], max_ms=_EDGE_TEXT_FIRST[1]
                ),
                text_turn_complete_ms=LatencyRange(
                    min_ms=_EDGE_TEXT_COMPLETE[0], max_ms=_EDGE_TEXT_COMPLETE[1]
                ),
                cold_start_add_ms=LatencyRange(
                    min_ms=_EDGE_COLD_ADD[0], max_ms=_EDGE_COLD_ADD[1]
                ),
                source_note=(
                    "Live voice turn measured 3.5 s first audio; five-prompt medians "
                    "2.53 s first audio / 5.23 s complete with real LLM replies. "
                    "Upstream Edge stalls/timeouts up to ~15 s were observed and "
                    "surface as explicit notices. Requires explicit opt-in."
                ),
            ),
        ]

    # GPU clone path (OmniVoice-class reference).
    gpu_basis = clone_basis
    estimates = [
        LatencyEstimate(
            id="local_clone_gpu",
            label=(
                "Local cloned voice (GPU, OmniVoice reference)"
                if clone_basis == "measured_reference"
                else "Local cloned voice (GPU, OmniVoice hardware-scaled estimate)"
            ),
            engine_reference=clone_reference,
            basis=gpu_basis,
            reply_assumption=(
                "Voice turn: ~3 s reply (2.98 s measured on the 4 GB GTX 1650 "
                "reference, 2 chunks). Text turn: two-sentence 11-13 s reply "
                "(2 chunks). Non-streaming: first audio arrives only after the "
                "first sentence finishes synthesizing."
            ),
            voice_turn_first_audio_ms=_scale_range(
                *_OMNI_VOICE_FIRST, clone_factor_min, max_factor=clone_factor_max
            ),
            voice_turn_complete_ms=_scale_range(
                *_OMNI_VOICE_COMPLETE, clone_factor_min, max_factor=clone_factor_max
            ),
            text_turn_first_audio_ms=_scale_range(
                *_OMNI_TEXT_FIRST, clone_factor_min, max_factor=clone_factor_max
            ),
            text_turn_complete_ms=_scale_range(
                *_OMNI_TEXT_COMPLETE, clone_factor_min, max_factor=clone_factor_max
            ),
            cold_start_add_ms=_scale_range(
                *_OMNI_COLD_ADD, clone_factor_min, max_factor=clone_factor_max
            ),
            source_note=(
                "Reference: GTX 1650 4 GB measured 16.4 s first audio / 32.2 s "
                "complete for a 3 s reply, 27-31 s first audio / 51.5-56.6 s "
                "complete for 11-13 s replies, and ~67-100 s cold lazy import + "
                "weight load. Chat UI 'Speaking' status fires before audio exists."
                + clone_source_extra
            ),
        )
    ]

    # Preset CPU streaming estimate is still useful on GPU hosts (e.g. Edge or
    # Pocket/Kokoro presets) and uses the measured CPU reference.
    if cpu_cores >= 8 and cpu_has_simd:
        preset_factor = 1.0
    elif cpu_cores >= 4:
        preset_factor = 1.2
    else:
        preset_factor = 1.6
    estimates.append(
        LatencyEstimate(
            id="local_preset_cpu",
            label="Local preset / CPU streaming voice",
            engine_reference=(
                "Pocket TTS multilingual measured on a 12-core AVX2 CPU "
                "(Kokoro/Piper are lighter but were not timed on this host)"
            ),
            basis="measured_reference" if preset_factor == 1.0 else "hardware_scaled",
            reply_assumption=(
                "Voice turn: short reply (~1-3 s audio). Text turn: two-sentence "
                "reply (~11-13 s audio). Includes measured LLM first-token time; "
                "local LLM speed varies."
            ),
            voice_turn_first_audio_ms=_scale_range(*_CPU_FIRST, preset_factor),
            voice_turn_complete_ms=_scale_range(*_CPU_VOICE_COMPLETE, preset_factor),
            text_turn_first_audio_ms=_scale_range(*_CPU_TEXT_FIRST, preset_factor),
            text_turn_complete_ms=_scale_range(*_CPU_TEXT_COMPLETE, preset_factor),
            cold_start_add_ms=_scale_range(*_CPU_COLD_ADD, preset_factor),
            source_note=(
                "Warm streaming synthesis measured ~2.0 s for 3.2 s of audio, "
                "~0.3-0.5 s to first 80 ms chunk; cold start 16.9 s. TTS chunking "
                "is per sentence for non-streaming engines."
            ),
        )
    )
    estimates.append(
        LatencyEstimate(
            id="edge_preset",
            label="Edge TTS preset (optional, network)",
            engine_reference="Edge TTS neural preset via network (never cloning)",
            basis="network_dependent",
            reply_assumption=(
                "Voice turn: short reply (~1-3 s audio). Text turn: two-sentence "
                "reply (~11-13 s audio). Includes measured LLM first-token time; "
                "provider and network latency dominate."
            ),
            voice_turn_first_audio_ms=LatencyRange(
                min_ms=_EDGE_VOICE_FIRST[0], max_ms=_EDGE_VOICE_FIRST[1]
            ),
            voice_turn_complete_ms=LatencyRange(
                min_ms=_EDGE_VOICE_COMPLETE[0], max_ms=_EDGE_VOICE_COMPLETE[1]
            ),
            text_turn_first_audio_ms=LatencyRange(
                min_ms=_EDGE_TEXT_FIRST[0], max_ms=_EDGE_TEXT_FIRST[1]
            ),
            text_turn_complete_ms=LatencyRange(
                min_ms=_EDGE_TEXT_COMPLETE[0], max_ms=_EDGE_TEXT_COMPLETE[1]
            ),
            cold_start_add_ms=LatencyRange(
                min_ms=_EDGE_COLD_ADD[0], max_ms=_EDGE_COLD_ADD[1]
            ),
            source_note=(
                "Live voice turn measured 3.5 s first audio; five-prompt medians "
                "2.53 s first audio / 5.23 s complete with real LLM replies. "
                "Upstream Edge stalls/timeouts up to ~15 s were observed and "
                "surface as explicit notices. Requires explicit opt-in."
            ),
        )
    )
    return estimates


def classify_hardware(
    cpu_cores: int,
    ram_mb: int,
    cuda_available: bool,
    vram_mb: int,
    mps_available: bool = False,
    gpu_name: str | None = None,
    installed_engines: dict[str, bool] | None = None,
    simd: dict[str, bool] | None = None,
    accelerators: list[dict[str, Any]] | None = None,
) -> HardwareProfile:
    """Assign one of the four VoxForge-style hardware tiers (first match wins)."""
    engines = installed_engines or {}
    simd_flags = {
        "avx": False,
        "avx2": False,
        "avx512": False,
        "neon": False,
        **(simd or {}),
    }
    gpu_available = cuda_available or mps_available
    effective_vram = vram_mb if cuda_available else (ram_mb if mps_available else 0)
    gpu_device: ComputeDevice = "cuda" if cuda_available else ("mps" if mps_available else "cpu")
    accel_list = accelerators
    if accel_list is None:
        accel_list = []
        if cuda_available:
            accel_list.append({"kind": "cuda", "name": gpu_name or "CUDA GPU", "vram_mb": vram_mb})
        elif mps_available:
            accel_list.append({"kind": "mps", "name": gpu_name or "Apple GPU", "vram_mb": ram_mb})

    tier: HardwareTier
    if gpu_available and effective_vram >= 8192 and ram_mb >= 16384:
        tier = "tier_4_enterprise"
    elif (gpu_available and effective_vram >= 4096) or ram_mb >= 12288:
        tier = "tier_3_pro"
    elif simd_flags["avx2"] or simd_flags["neon"] or ram_mb >= 6144:
        tier = "tier_2_standard"
    else:
        tier = "tier_1_minimal"

    if tier == "tier_4_enterprise":
        stt_device: ComputeDevice = gpu_device
        stt_model = "large-v3-turbo"
        tts_device: ComputeDevice = gpu_device
    elif tier == "tier_3_pro":
        # Keep STT on CPU int8 so cloned TTS has VRAM headroom on 4 GB GPUs.
        stt_device = "cpu"
        stt_model = "small"
        tts_device = gpu_device if gpu_available else "cpu"
    elif tier == "tier_2_standard":
        stt_device = "cpu"
        stt_model = "small"
        tts_device = "cpu"
    else:
        stt_device = "cpu"
        stt_model = "base"
        tts_device = "cpu"

    recommended_preset = "piper" if tier == "tier_1_minimal" else "kokoro"
    latency_estimates = estimate_latency(
        cpu_cores=cpu_cores,
        ram_mb=ram_mb,
        cuda_available=cuda_available,
        mps_available=mps_available,
        vram_mb=vram_mb,
        simd=simd_flags,
    )
    return HardwareProfile(
        tier=tier,
        tier_label=TIER_LABELS[tier],
        cpu_cores=cpu_cores,
        ram_mb=ram_mb,
        cuda_available=cuda_available,
        mps_available=mps_available,
        vram_mb=vram_mb,
        gpu_name=gpu_name,
        stt_device=stt_device,
        stt_model=stt_model,
        tts_device=tts_device,
        recommended_clone_tts=TIER_RECOMMENDED_CLONE[tier],
        recommended_preset_tts=recommended_preset,
        recommended_tts_engines=list(TIER_RECOMMENDED_ENGINES[tier]),
        installed_engines=engines,
        simd=simd_flags,
        accelerators=accel_list,
        latency_disclaimer=LATENCY_DISCLAIMER,
        latency_estimates=latency_estimates,
    )


def _detect_ram_mb() -> int:
    system = platform.system()
    if system == "Windows":
        class MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatusEx()
        status.dwLength = ctypes.sizeof(MemoryStatusEx)
        windll = getattr(ctypes, "windll", None)
        if windll is not None and windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullTotalPhys // (1024 * 1024))
    elif hasattr(os, "sysconf"):
        try:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            return int((pages * page_size) // (1024 * 1024))
        except (ValueError, OSError):
            pass
    return 4096


def _detect_nvidia_smi() -> tuple[bool, int, str | None]:
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return False, 0, None
        first_line = proc.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) >= 2:
            return True, int(float(parts[1])), parts[0]
    except (OSError, ValueError, subprocess.SubprocessError):
        return False, 0, None
    return False, 0, None


def _windows_simd() -> dict[str, bool]:
    flags = {"avx": False, "avx2": False, "avx512": False, "neon": False}
    machine = platform.machine().lower()
    if machine in {"arm64", "aarch64"}:
        flags["neon"] = True
        return flags
    try:
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return flags
        kernel32 = windll.kernel32
        # PF_AVX_INSTRUCTIONS_AVAILABLE = 39, PF_AVX2 = 40, PF_AVX512F = 41.
        flags["avx"] = bool(kernel32.IsProcessorFeaturePresent(39))
        flags["avx2"] = bool(kernel32.IsProcessorFeaturePresent(40))
        flags["avx512"] = bool(kernel32.IsProcessorFeaturePresent(41))
    except Exception:
        pass
    return flags


def _linux_simd() -> dict[str, bool]:
    flags = {"avx": False, "avx2": False, "avx512": False, "neon": False}
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="ignore") as fh:
            text = fh.read().lower()
    except OSError:
        return flags
    flag_tokens = {
        token
        for line in text.splitlines()
        if line.startswith(("flags", "features"))
        for token in line.split(":", 1)[-1].split()
    }
    flags["avx"] = "avx" in flag_tokens
    flags["avx2"] = "avx2" in flag_tokens
    flags["avx512"] = any(tok.startswith("avx512") for tok in flag_tokens)
    flags["neon"] = bool({"neon", "asimd"} & flag_tokens) or platform.machine().lower() in {
        "arm64",
        "aarch64",
    }
    return flags


def _macos_simd() -> dict[str, bool]:
    flags = {"avx": False, "avx2": False, "avx512": False, "neon": False}
    machine = platform.machine().lower()
    if machine in {"arm64", "aarch64"}:
        flags["neon"] = True
        return flags
    try:
        proc = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.features", "machdep.cpu.leaf7_features"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        tokens = proc.stdout.upper().split()
        flags["avx"] = "AVX1.0" in tokens or "AVX" in tokens
        flags["avx2"] = "AVX2" in tokens
        flags["avx512"] = "AVX512F" in tokens
    except (OSError, subprocess.SubprocessError):
        pass
    return flags


def detect_simd() -> dict[str, bool]:
    """Probe CPU SIMD feature flags without third-party dependencies."""
    system = platform.system()
    if system == "Windows":
        return _windows_simd()
    if system == "Linux":
        return _linux_simd()
    if system == "Darwin":
        return _macos_simd()
    machine = platform.machine().lower()
    return {"avx": False, "avx2": False, "avx512": False, "neon": machine in {"arm64", "aarch64"}}


def detect_installed_engines() -> dict[str, bool]:
    """Check which optional speech libraries exist in the Python environment."""
    candidates = {
        "faster-whisper": "faster_whisper",
        "onnxruntime": "onnxruntime",
        "soundfile": "soundfile",
        "pocket-tts": "pocket_tts",
        "pocket-tts-multilingual": "pocket_tts",
        "chatterbox-nano": "chatterbox",
        "chatterbox-turbo": "chatterbox",
        "chatterbox-multilingual": "chatterbox",
        "qwen3-tts": "qwen_tts",
        "indicf5": "transformers",
        "omnivoice": "omnivoice",
        "kokoro": "kokoro_onnx",
        "piper": "piper",
        "edge-tts": "edge_tts",
        "openai-compatible-tts": "httpx",
    }
    return {
        name: importlib.util.find_spec(module) is not None
        for name, module in candidates.items()
    }


def probe_hardware(probe_gpu: bool = True) -> HardwareProfile:
    """Inspect local CPU, RAM, GPU VRAM, SIMD flags, and installed speech packages."""
    cpu_cores = os.cpu_count() or 2
    ram_mb = _detect_ram_mb()
    cuda_available = False
    mps_available = False
    vram_mb = 0
    gpu_name: str | None = None

    if probe_gpu:
        cuda_available, vram_mb, gpu_name = _detect_nvidia_smi()
        if not cuda_available and platform.system() == "Darwin" and platform.machine() == "arm64":
            mps_available = True
            gpu_name = gpu_name or "Apple Silicon GPU"

    installed = detect_installed_engines()
    return classify_hardware(
        cpu_cores=cpu_cores,
        ram_mb=ram_mb,
        cuda_available=cuda_available,
        vram_mb=vram_mb,
        mps_available=mps_available,
        gpu_name=gpu_name,
        installed_engines=installed,
        simd=detect_simd(),
    )
