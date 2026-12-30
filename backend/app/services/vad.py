from __future__ import annotations

import hashlib
import logging
import math
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME_MS = 32
FRAME_SAMPLES = 512  # 32 ms @ 16 kHz
FRAME_BYTES = FRAME_SAMPLES * 2
# Official snakers4/silero-vad v5.1.2 silero_vad.onnx (MIT, 2,327,524 bytes).
SILERO_VAD_V5_SHA256 = "2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass(slots=True)
class VadEvent:
    kind: Literal["speech_start", "barge_in", "speech_end"]
    pcm16: bytes = b""


class _SileroOnnxScorer:
    """Optional Silero VAD v5 ONNX scorer with persistent recurrent state."""

    def __init__(self, model_path: Path) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(model_path), sess_options=opts, providers=["CPUExecutionProvider"]
        )
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._sr = np.array(SAMPLE_RATE, dtype=np.int64)
        self._context = np.zeros((1, 64), dtype=np.float32)

    def reset(self) -> None:
        self._state.fill(0.0)
        self._context.fill(0.0)

    def score(self, frame_f32: np.ndarray) -> float:
        x = frame_f32.reshape(1, -1)
        x_with_ctx = np.concatenate([self._context, x], axis=1)
        self._context = x[:, -64:].copy()
        inputs = {"input": x_with_ctx, "state": self._state, "sr": self._sr}
        out, new_state = self._session.run(None, inputs)
        self._state = new_state
        return float(out[0][0])


def _energy_score(frame_f32: np.ndarray) -> float:
    """Deterministic speech probability proxy when Silero ONNX model is absent."""
    rms = float(np.sqrt(np.mean(np.square(frame_f32))))
    if rms <= 0.006:
        return 0.05
    # Map typical speech RMS (0.02..0.25) smoothly into [0.35..0.98].
    normalized = min(1.0, max(0.0, (rms - 0.008) / 0.14))
    return 0.25 + 0.73 * math.sqrt(normalized)


class VoiceActivityDetector:
    """Stateful VAD with pre-roll ring buffer and stricter barge-in threshold."""

    def __init__(
        self,
        *,
        threshold: float = 0.55,
        barge_threshold: float = 0.75,
        silence_ms: int = 320,
        preroll_ms: int = 400,
        onset_frames: int = 3,
        barge_frames: int = 6,
        max_utterance_ms: int = 20000,
        silero_model_path: Path | None = None,
        use_silero: bool = True,
    ) -> None:
        self._threshold = threshold
        self._barge_threshold = barge_threshold
        self._silence_frames = max(1, round(silence_ms / FRAME_MS))
        preroll_count = max(1, round(preroll_ms / FRAME_MS))
        self._preroll: deque[bytes] = deque(maxlen=preroll_count)
        self._onset_frames = max(1, onset_frames)
        self._barge_frames = max(1, barge_frames)
        self._max_utterance_frames = max(10, round(max_utterance_ms / FRAME_MS))

        self._scorer: _SileroOnnxScorer | None = None
        if use_silero and silero_model_path is not None and silero_model_path.is_file():
            try:
                actual_sha256 = _file_sha256(silero_model_path)
                if actual_sha256 != SILERO_VAD_V5_SHA256:
                    raise ValueError(
                        "unexpected SHA-256 "
                        f"{actual_sha256} (expected pinned v5.1.2 {SILERO_VAD_V5_SHA256})"
                    )
                self._scorer = _SileroOnnxScorer(silero_model_path)
                logger.info("Loaded Silero VAD ONNX from %s", silero_model_path)
            except Exception as exc:
                logger.warning("Falling back to energy VAD (Silero load failed: %s)", exc)

        self._in_speech = False
        self._voiced_streak = 0
        self._barge_streak = 0
        self._silence_streak = 0
        self._utterance_frames: list[bytes] = []

    @property
    def in_speech(self) -> bool:
        return self._in_speech

    def reset(self) -> None:
        self._in_speech = False
        self._voiced_streak = 0
        self._barge_streak = 0
        self._silence_streak = 0
        self._utterance_frames.clear()
        self._preroll.clear()
        if self._scorer is not None:
            self._scorer.reset()

    def _speech_probability(self, pcm16: bytes) -> float:
        arr = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        if self._scorer is not None:
            return self._scorer.score(arr)
        return _energy_score(arr)

    def process_frame(self, pcm16: bytes, *, assistant_speaking: bool) -> list[VadEvent]:
        """Consume one 32 ms PCM16 16 kHz mono frame and return triggered VAD events."""
        if len(pcm16) != FRAME_BYTES:
            return []

        prob = self._speech_probability(pcm16)
        events: list[VadEvent] = []

        if not self._in_speech:
            self._preroll.append(pcm16)
            active_threshold = self._barge_threshold if assistant_speaking else self._threshold

            if prob >= active_threshold:
                if assistant_speaking:
                    self._barge_streak += 1
                    if self._barge_streak >= self._barge_frames:
                        self._barge_streak = 0
                        self._in_speech = True
                        self._silence_streak = 0
                        self._utterance_frames = list(self._preroll)
                        events.append(VadEvent(kind="barge_in"))
                        events.append(VadEvent(kind="speech_start"))
                else:
                    self._voiced_streak += 1
                    if self._voiced_streak >= self._onset_frames:
                        self._voiced_streak = 0
                        self._in_speech = True
                        self._silence_streak = 0
                        self._utterance_frames = list(self._preroll)
                        events.append(VadEvent(kind="speech_start"))
            else:
                self._voiced_streak = 0
                self._barge_streak = 0
            return events

        # Active utterance capture.
        self._utterance_frames.append(pcm16)
        if prob >= self._threshold:
            self._silence_streak = 0
        else:
            self._silence_streak += 1

        if (
            self._silence_streak >= self._silence_frames
            or len(self._utterance_frames) >= self._max_utterance_frames
        ):
            combined = b"".join(self._utterance_frames)
            self._in_speech = False
            self._voiced_streak = 0
            self._barge_streak = 0
            self._silence_streak = 0
            self._utterance_frames.clear()
            self._preroll.clear()
            events.append(VadEvent(kind="speech_end", pcm16=combined))

        return events
