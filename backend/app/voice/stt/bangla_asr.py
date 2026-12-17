"""Bangla STT via the OmiKhan Whisper-Medium CT2 fine-tune (forced bn)."""
from __future__ import annotations

from pathlib import Path

from app.voice.stt.base import STTAdapter, TranscribeResult
from app.voice.stt.whisper import _INSTALL_HINT, _load_whisper


class BanglaASRAdapter(STTAdapter):
    engine_name = "bangla-asr"

    def __init__(self, model_dir: str | Path, device: str = "auto",
                 compute_type: str = "int8"):
        self.model_dir = Path(model_dir)
        self.device = device
        self.compute_type = compute_type
        self._model = None

    def _get_model(self):
        if self._model is None:
            if not self.model_dir.is_dir():
                raise RuntimeError(
                    f"Bangla ASR model directory not found: {self.model_dir} — "
                    "download it via POST /api/models/bangla-asr-ct2/download")
            self._model = _load_whisper(self.model_dir, self.device, self.compute_type)
            # Known quirk of this CT2 fine-tune: generation length guard.
            try:
                if hasattr(self._model, "max_length"):
                    self._model.max_length = 880
            except Exception:
                pass
        return self._model

    def _transcribe_sync(self, audio_path: str, language: str | None) -> TranscribeResult:
        model = self._get_model()
        try:  # re-assert per call in case the attribute is reset lazily
            if hasattr(model, "max_length"):
                model.max_length = 880
        except Exception:
            pass
        audio_input: object = audio_path
        try:
            from app.voice.audio import load_wav_samples

            samples, _sr = load_wav_samples(audio_path)
            if len(samples):
                audio_input = samples
        except Exception:
            audio_input = audio_path
        segments, info = model.transcribe(audio_input, language="bn")
        text = "".join(seg.text for seg in segments).strip()
        return TranscribeResult(
            text=text,
            language="bn",
            duration_s=float(getattr(info, "duration", 0.0) or 0.0),
            engine=self.engine_name,
        )
