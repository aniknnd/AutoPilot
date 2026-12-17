"""Multilingual STT via faster-whisper (Systran CT2 whisper-small)."""
from __future__ import annotations

from pathlib import Path

from app.voice.stt.base import STTAdapter, TranscribeResult

_INSTALL_HINT = (
    "faster-whisper is not installed; run: cd backend && uv pip install faster-whisper")


def _load_whisper(model_dir: str | Path, device: str, compute_type: str):
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(_INSTALL_HINT) from exc
    if not Path(model_dir).is_dir():
        raise RuntimeError(
            f"whisper model directory not found: {model_dir} — download it via "
            "POST /api/models/whisper-small/download")
    return WhisperModel(str(model_dir), device=device, compute_type=compute_type)


class WhisperAdapter(STTAdapter):
    engine_name = "whisper-small"

    def __init__(self, model_dir: str | Path, device: str = "auto",
                 compute_type: str = "int8"):
        self.model_dir = Path(model_dir)
        self.device = device
        self.compute_type = compute_type
        self._model = None

    def _get_model(self):
        if self._model is None:
            self._model = _load_whisper(self.model_dir, self.device, self.compute_type)
        return self._model

    def _transcribe_sync(self, audio_path: str, language: str | None) -> TranscribeResult:
        model = self._get_model()
        # Feed decoded float32 samples directly: avoids faster-whisper's
        # PyAV decode path (av version incompatibilities) — callers pass
        # 16k wav (api layer decodes via ffmpeg) and this handles wav too.
        audio_input: object = audio_path
        try:
            from app.voice.audio import load_wav_samples

            samples, _sr = load_wav_samples(audio_path)
            if len(samples):
                audio_input = samples
        except Exception:
            audio_input = audio_path
        segments, info = model.transcribe(audio_input, language=language or None)
        text = "".join(seg.text for seg in segments).strip()
        return TranscribeResult(
            text=text,
            language=getattr(info, "language", "") or (language or ""),
            duration_s=float(getattr(info, "duration", 0.0) or 0.0),
            engine=self.engine_name,
        )
