"""Qwen3-TTS 0.6B CustomVoice provider (OPTIONAL, English only).

Real lazy code path using ``qwen_tts.Qwen3TTSModel``.  torch/transformers/
qwen-tts are heavy optional extras and are deliberately NOT installed by
default; missing deps raise a RuntimeError with the pip hint.
"""
from __future__ import annotations

import io
import wave
from pathlib import Path

import numpy as np

from app.voice.tts.base import TTSProvider, chunk_text

_INSTALL_HINT = (
    "Qwen3-TTS needs optional deps; install with: "
    "cd backend && uv pip install qwen-tts torch transformers"
)


def _np_to_wav(samples: np.ndarray, sr: int) -> bytes:
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    if peak > 1.0:
        samples = samples / peak
    pcm = (samples * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


class QwenTTSProvider(TTSProvider):
    engine_name = "qwen3-tts"

    def __init__(self, model_dir: str | Path | None = None, device: str = "auto"):
        self.model_dir = Path(model_dir) if model_dir else None
        self.device = device
        self._model = None

    def _get_model(self):
        if self._model is not None:
            return self._model
        try:
            import torch  # noqa: F401
            from qwen_tts import Qwen3TTSModel
        except ImportError as exc:
            raise RuntimeError(_INSTALL_HINT) from exc
        if self.model_dir is None or not self.model_dir.is_dir():
            raise RuntimeError(
                f"Qwen3-TTS model directory not found: {self.model_dir} — "
                "download via POST /api/models/qwen3-tts-0.6b/download")
        device_map = "auto" if self.device == "auto" else self.device
        self._model = Qwen3TTSModel.from_pretrained(
            str(self.model_dir), device_map=device_map)
        return self._model

    def _synthesize_sync(self, text: str, language: str, voice: str,
                         speed: float | None) -> bytes:
        if (language or "").lower()[:2] != "en":
            raise ValueError(
                "Qwen3-TTS-0.6B-CustomVoice supports English only (no official "
                "Bengali); use Piper/IndicF5 for bn")
        if not (text or "").strip():
            raise ValueError("text must not be empty")
        model = self._get_model()
        speaker = voice if voice and voice != "default" else "Vivian"
        wavs: list[np.ndarray] = []
        sr = 24000
        for chunk in chunk_text(text):
            result = model.generate_custom_voice(
                text=chunk, language="English", speaker=speaker)
            # qwen-tts returns (wavs, sr); tolerate a bare array too
            if isinstance(result, tuple):
                chunk_wavs, sr = result
            else:
                chunk_wavs = result
            for w in chunk_wavs:
                wavs.append(np.asarray(w, dtype=np.float32).reshape(-1))
        if not wavs:
            raise RuntimeError("Qwen3-TTS produced no audio")
        return _np_to_wav(np.concatenate(wavs), int(sr))
