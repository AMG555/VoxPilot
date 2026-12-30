from __future__ import annotations

import types
from typing import Any

import pytest

from app.services.tts.engines import OmniVoiceEngine


class _FakeCuda:
    def __init__(
        self,
        *,
        capability: tuple[int, int] = (7, 5),
        bf16: bool = True,
        vram_mib: int = 4095,
    ) -> None:
        self._capability = capability
        self._bf16 = bf16
        self._vram_mib = vram_mib

    def get_device_capability(self, _index: int) -> tuple[int, int]:
        return self._capability

    def get_device_properties(self, _index: int) -> Any:
        return types.SimpleNamespace(total_memory=self._vram_mib * 1024 * 1024)

    def is_bf16_supported(self) -> bool:
        return self._bf16


def _fake_torch(
    *,
    capability: tuple[int, int] = (7, 5),
    bf16: bool = True,
    vram_mib: int = 4095,
) -> Any:
    return types.SimpleNamespace(
        float16="fp16",
        bfloat16="bf16",
        float32="fp32",
        cuda=_FakeCuda(capability=capability, bf16=bf16, vram_mib=vram_mib),
    )


def _patch_rates(
    monkeypatch: pytest.MonkeyPatch, rates: dict[str, float | None]
) -> None:
    def fake_rate(_torch_mod: Any, dtype: Any) -> float | None:
        return rates.get(dtype)

    monkeypatch.setattr(
        OmniVoiceEngine, "_probe_matmul_rate", staticmethod(fake_rate)
    )


def test_pick_cuda_dtype_prefers_fp32_on_4gb_turing_when_faster(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_rates(monkeypatch, {"fp16": 0.34, "bf16": 1.57, "fp32": 1.69})
    dtype = OmniVoiceEngine._pick_cuda_dtype(_fake_torch())
    assert dtype == "fp32"


def test_pick_cuda_dtype_keeps_bf16_without_clear_fp32_margin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_rates(monkeypatch, {"fp16": 0.34, "bf16": 1.57, "fp32": 1.60})
    dtype = OmniVoiceEngine._pick_cuda_dtype(_fake_torch())
    assert dtype == "bf16"


def test_pick_cuda_dtype_keeps_bf16_on_tensor_core_gpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_rates(monkeypatch, {"fp16": 400.0, "bf16": 500.0, "fp32": 50.0})
    dtype = OmniVoiceEngine._pick_cuda_dtype(
        _fake_torch(capability=(8, 6), vram_mib=8192)
    )
    assert dtype == "bf16"


def test_pick_cuda_dtype_skips_fp32_when_vram_too_small(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Any] = []

    def fake_rate(_torch_mod: Any, dtype: Any) -> float | None:
        seen.append(dtype)
        return {"fp16": 1.0, "bf16": 2.0, "fp32": 100.0}.get(dtype)

    monkeypatch.setattr(
        OmniVoiceEngine, "_probe_matmul_rate", staticmethod(fake_rate)
    )
    dtype = OmniVoiceEngine._pick_cuda_dtype(
        _fake_torch(bf16=False, vram_mib=2048)
    )
    assert dtype == "fp16"
    assert "fp32" not in seen


def test_pick_cuda_dtype_uses_fp32_on_pascal_without_bf16(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_rates(monkeypatch, {"fp16": 0.5, "bf16": None, "fp32": 50.0})
    dtype = OmniVoiceEngine._pick_cuda_dtype(
        _fake_torch(capability=(6, 1), bf16=False, vram_mib=6144)
    )
    assert dtype == "fp32"


def test_pick_cuda_dtype_falls_back_when_probes_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_rates(monkeypatch, {"fp16": None, "bf16": None, "fp32": None})
    assert (
        OmniVoiceEngine._pick_cuda_dtype(_fake_torch(capability=(8, 0)))
        == "bf16"
    )
    assert (
        OmniVoiceEngine._pick_cuda_dtype(_fake_torch(capability=(7, 5)))
        == "fp16"
    )
