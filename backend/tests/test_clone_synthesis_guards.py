from __future__ import annotations

from typing import Literal

import numpy as np
import pytest

from app.routers.ws_tts import (
    LOCAL_CLONE_TTS_TIMEOUT_S,
    _tts_timeout_for_resolution,
)
from app.services.tts.engines import _extract_audio_array, _level_clone_audio
from app.services.tts.router import TTSResolution


def _resolution(
    engine_id: str, mode: Literal["clone", "preset", "fallback"]
) -> TTSResolution:
    return TTSResolution(
        requested_voice_id="voice",
        resolved_voice_id="voice",
        engine_id=engine_id,
        mode=mode,
        language="ml-IN",
        fallback_reason=None,
        uses_network=engine_id == "edge-tts",
        notice=None,
    )


def test_local_clone_timeout_exceeds_remote_cap() -> None:
    assert LOCAL_CLONE_TTS_TIMEOUT_S > 20.0
    assert _tts_timeout_for_resolution(_resolution("omnivoice", "clone")) == (
        LOCAL_CLONE_TTS_TIMEOUT_S
    )
    assert _tts_timeout_for_resolution(_resolution("indicf5", "fallback")) == (
        LOCAL_CLONE_TTS_TIMEOUT_S
    )
    assert _tts_timeout_for_resolution(_resolution("edge-tts", "preset")) == 20.0
    assert _tts_timeout_for_resolution(None) == 20.0


def test_extract_audio_array_accepts_dict_payload_and_sanitizes_nan() -> None:
    payload = {"tts_speech": np.array([[0.25, np.nan, np.inf, -0.5]], dtype=np.float32)}
    arr = _extract_audio_array([payload])
    assert arr.shape == (4,)
    assert np.all(np.isfinite(arr))
    np.testing.assert_allclose(arr, [0.25, 0.0, 0.0, -0.5])


def test_level_clone_audio_normalizes_rms_without_clipping() -> None:
    constant = np.full(2400, 0.01, dtype=np.float32)
    np.testing.assert_allclose(_level_clone_audio(constant), 0.0, atol=1e-7)

    sine = np.sin(np.linspace(0.0, 20.0 * np.pi, 2400, dtype=np.float32)) * 0.01
    leveled = _level_clone_audio(sine)
    rms = float(np.sqrt(np.mean(leveled.astype(np.float64) ** 2)))
    assert 0.075 <= rms <= 0.105
    assert float(np.max(np.abs(leveled))) <= 0.95

    spiky = np.zeros(2400, dtype=np.float32)
    spiky[0] = 20.0
    capped = _level_clone_audio(spiky)
    assert float(np.max(np.abs(capped))) <= 0.95 + 1e-6
    assert _level_clone_audio(np.zeros(0, dtype=np.float32)).size == 0


@pytest.mark.parametrize("bad", [np.zeros(0, dtype=np.float32), np.array([np.nan])])
def test_extract_audio_array_handles_empty_or_nan(bad: np.ndarray) -> None:
    arr = _extract_audio_array(bad)
    assert np.all(np.isfinite(arr))
