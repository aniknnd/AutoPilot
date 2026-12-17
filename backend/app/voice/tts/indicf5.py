"""IndicF5 TTS provider (OPTIONAL, gated ai4bharat/IndicF5).

Real lazy code path: loads the checkpoint with transformers
``AutoModel.from_pretrained(..., trust_remote_code=True)`` and calls the
bundled model's generation entry point with the reference prompt.
torch/transformers are NOT installed by default — missing deps or a
missing/gated model raise clear RuntimeErrors.
"""
from __future__ import annotations

import io
import inspect
import wave
from pathlib import Path

import numpy as np

from app.voice.tts.base import TTSProvider, chunk_text
from app.voice.tts.qwen import _np_to_wav

_INSTALL_HINT = (
    "IndicF5 needs optional deps; install with: "
    "cd backend && uv pip install torch transformers safetensors soundfile"
)


class IndicF5TTSProvider(TTSProvider):
    engine_name = "indicf5"

    def __init__(
        self,
        model_dir: str | Path | None = None,
        ref_audio_path: str | Path | None = None,
        ref_text: str = "",
    ):
        self.model_dir = Path(model_dir) if model_dir else None
        self.ref_audio_path = Path(ref_audio_path) if ref_audio_path else None
        self.ref_text = ref_text
        self._model = None

    def _get_model(self):
        if self._model is not None:
            return self._model
        try:
            import torch  # noqa: F401
            from transformers import AutoModel
        except ImportError as exc:
            raise RuntimeError(_INSTALL_HINT) from exc
        if self.model_dir is None or not self.model_dir.is_dir():
            raise RuntimeError(
                f"IndicF5 model directory not found: {self.model_dir} — the repo "
                "ai4bharat/IndicF5 is gated: set HF_TOKEN (granted access) and "
                "download via POST /api/models/indicf5/download")
        self._model = AutoModel.from_pretrained(
            str(self.model_dir), trust_remote_code=True)
        return self._model

    def _generate_chunk(self, model, text: str) -> tuple[np.ndarray, int]:
        """Call the bundled IndicF5 generation API (signature-tolerant)."""
        ref = self.ref_audio_path
        attempts = [
            {"text": text, "ref_audio": str(ref) if ref else None,
             "ref_text": self.ref_text},
            {"text": text, "ref_audio_path": str(ref) if ref else None,
             "ref_text": self.ref_text},
            {"text": text},
        ]
        fn = None
        for name in ("generate", "infer", "synthesize", "__call__"):
            cand = getattr(model, name, None)
            if callable(cand):
                fn = cand
                break
        if fn is None:
            raise RuntimeError(
                "IndicF5 model exposes no generate/infer/synthesize entry point")
        last_exc: Exception | None = None
        import torch

        for kwargs in attempts:
            kwargs = {k: v for k, v in kwargs.items()
                      if k in inspect.signature(fn).parameters or True}
            try:
                with torch.no_grad():
                    result = fn(**{k: v for k, v in kwargs.items() if v is not None}
                                or {"text": text})
                break
            except TypeError as exc:
                last_exc = exc
                continue
        else:
            raise RuntimeError(f"IndicF5 generation failed: {last_exc}") from last_exc
        sr = int(getattr(model, "sampling_rate", 24000) or 24000)
        if isinstance(result, tuple):
            if len(result) == 2 and isinstance(result[1], (int, float)):
                sr = int(result[1])
                arr = result[0]
            else:
                arr = result[0]
        else:
            arr = result
        arr = np.asarray(arr, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr.reshape(-1)
        return arr, sr

    def _synthesize_sync(self, text: str, language: str, voice: str,
                         speed: float | None) -> bytes:
        if not (text or "").strip():
            raise ValueError("text must not be empty")
        if self.ref_audio_path is None:
            raise RuntimeError(
                "IndicF5 needs a reference prompt wav (ref_audio_path) — "
                "pass one from the model's prompts/ dir or a recorded sample")
        model = self._get_model()
        wavs: list[np.ndarray] = []
        sr = 24000
        for chunk in chunk_text(text):
            arr, sr = self._generate_chunk(model, chunk)
            wavs.append(arr)
        if not wavs:
            raise RuntimeError("IndicF5 produced no audio")
        return _np_to_wav(np.concatenate(wavs), sr)
