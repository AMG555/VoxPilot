from __future__ import annotations

import types
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.runtime_settings import normalize_omnivoice_num_step
from app.services.tts.base import SpeakerCacheManager
from app.services.tts.engines import OmniVoiceEngine


@pytest.mark.parametrize("value", [0, 4, 12, 24, 64, "16"])
def test_normalize_omnivoice_num_step_accepts_default_and_range(value: Any) -> None:
    assert normalize_omnivoice_num_step(value) == int(value)


@pytest.mark.parametrize(
    "value", [None, True, False, -1, 1, 3, 65, 999, "fast", 12.5]
)
def test_normalize_omnivoice_num_step_rejects_invalid(value: Any) -> None:
    assert normalize_omnivoice_num_step(value) is None


def test_settings_api_validates_persists_and_configures_omnivoice_steps(
    tmp_path: Path,
) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app) as client:
        initial = client.get("/api/settings")
        assert initial.status_code == 200
        assert initial.json()["omnivoice_num_step"] == 0
        assert app.state.tts_router.omnivoice_num_step == 0

        for bad in (1, 2, 3, 65, True):
            resp = client.patch("/api/settings", json={"omnivoice_num_step": bad})
            assert resp.status_code == 422, (bad, resp.text)
            assert resp.json()["detail"]["code"] == "INVALID_OMNIVOICE_NUM_STEP"
        assert client.get("/api/settings").json()["omnivoice_num_step"] == 0

        patched = client.patch("/api/settings", json={"omnivoice_num_step": 12})
        assert patched.status_code == 200, patched.text
        assert patched.json()["omnivoice_num_step"] == 12
        assert app.state.tts_router.omnivoice_num_step == 12

        # Other settings updates must not reset the OmniVoice step override.
        unrelated = client.patch("/api/settings", json={"edge_tts_enabled": True})
        assert unrelated.status_code == 200
        assert unrelated.json()["omnivoice_num_step"] == 12
        assert app.state.tts_router.omnivoice_num_step == 12

    restarted = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(restarted) as client2:
        assert client2.get("/api/settings").json()["omnivoice_num_step"] == 12
        assert restarted.state.tts_router.omnivoice_num_step == 12
        reset = client2.patch("/api/settings", json={"omnivoice_num_step": 0})
        assert reset.status_code == 200
        assert reset.json()["omnivoice_num_step"] == 0
        assert restarted.state.tts_router.omnivoice_num_step == 0


def test_settings_seed_omnivoice_steps_from_env_and_ignore_invalid(
    tmp_path: Path, caplog: Any
) -> None:
    seeded = create_app(
        settings=Settings(data_dir=tmp_path / "valid", omnivoice_num_step=10),
        probe_gpu=False,
    )
    with TestClient(seeded) as client:
        assert client.get("/api/settings").json()["omnivoice_num_step"] == 10
        assert seeded.state.tts_router.omnivoice_num_step == 10

    with caplog.at_level("WARNING", logger="app.services.runtime_settings"):
        invalid = create_app(
            settings=Settings(data_dir=tmp_path / "invalid", omnivoice_num_step=2),
            probe_gpu=False,
        )
        with TestClient(invalid) as client:
            assert client.get("/api/settings").json()["omnivoice_num_step"] == 0
            assert invalid.state.tts_router.omnivoice_num_step == 0
    assert "Ignoring invalid OMNIVOICE_NUM_STEP" in caplog.text


class _FakeModel:
    def __init__(self) -> None:
        self.generate_calls: list[dict[str, Any]] = []

    def create_voice_clone_prompt(
        self, *, ref_audio: Any, ref_text: str, preprocess_prompt: bool
    ) -> object:
        return object()

    def generate(self, **kwargs: Any) -> list[np.ndarray]:
        self.generate_calls.append(kwargs)
        return [np.full(2400, 0.1, dtype=np.float32)]


class _FakeFastDecoder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def generate(self, **kwargs: Any) -> np.ndarray:
        self.calls.append(kwargs)
        return np.full(4800, 0.2, dtype=np.float32)


def _profile(tmp_path: Path, num_step: int = 24) -> Any:
    return types.SimpleNamespace(
        id="profile-steps",
        language="en-US",
        reference_wav_path=str(tmp_path / "ref.wav"),
        reference_transcript="Reference sentence.",
        metadata={"num_step": num_step},
    )


def test_omnivoice_engine_applies_bundle_default_and_override(tmp_path: Path) -> None:
    engine = OmniVoiceEngine(
        "cpu",
        SpeakerCacheManager(tmp_path / "voices"),
        tmp_path / "models",
        restricted_acknowledged=True,
    )
    model = _FakeModel()
    fast = _FakeFastDecoder()
    engine._model = model
    engine._fast_decoder = fast  # type: ignore[assignment]

    engine._synth_sync("hello", _profile(tmp_path, 24), "en-US", 1.0)
    assert fast.calls[-1]["num_step"] == 24

    engine.set_num_step_override(12)
    engine._synth_sync("hello", _profile(tmp_path, 24), "en-US", 1.0)
    assert fast.calls[-1]["num_step"] == 12

    # Stock generate path receives the same override.
    engine._fast_decoder = None
    engine._synth_sync("hello", _profile(tmp_path, 24), "en-US", 1.0)
    assert model.generate_calls[-1]["num_step"] == 12

    # 0 restores the bundle default; invalid values also fall back to it.
    engine.set_num_step_override(0)
    engine._synth_sync("hello", _profile(tmp_path, 24), "en-US", 1.0)
    assert model.generate_calls[-1]["num_step"] == 24
    engine.set_num_step_override(2)
    assert engine._num_step_override == 0
    engine.set_num_step_override(100)
    assert engine._num_step_override == 0

    # Constructor override is sanitized and applied before any setter call.
    configured = OmniVoiceEngine(
        "cpu",
        SpeakerCacheManager(tmp_path / "voices"),
        tmp_path / "models",
        restricted_acknowledged=True,
        num_step_override=16,
    )
    assert configured._resolve_num_step(_profile(tmp_path, 24)) == 16
    configured.set_num_step_override(0)
    assert configured._resolve_num_step(_profile(tmp_path, 24)) == 24
