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
