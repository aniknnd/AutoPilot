"""Piper TTS (offline ONNX voices, rhasspy/piper-voices).

Real synthesis path via piper_tts.PiperVoice: long text is split into
<=400-char sentence chunks, each chunk is synthesized to its own WAV
in memory, and the PCM frames are concatenated into one WAV.
"""
from __future__ import annotations

import io
import wave
from pathlib import Path

from app.voice.tts.base import TTSProvider, chunk_text

_INSTALL_HINT = "piper-tts is not installed; run: cd backend && uv pip install piper-tts"
_MODEL_HINT = {
    "bn": "POST /api/models/piper-bn-google-medium/download",
    "en": "POST /api/models/piper-en-lessac-medium/download",
}


def _load_piper():
    try:
        from piper_tts.config import SynthesisConfig
        from piper_tts.voice import PiperVoice
        return PiperVoice, SynthesisConfig
    except ImportError:
        pass
    try:  # older package name
        from piper.config import SynthesisConfig  # type: ignore
        from piper.voice import PiperVoice  # type: ignore
        return PiperVoice, SynthesisConfig
    except ImportError as exc:
        raise RuntimeError(_INSTALL_HINT) from exc


class PiperTTSProvider(TTSProvider):
    engine_name = "piper"

    def __init__(
        self,
        voices: dict[str, tuple[str | Path, str | Path]],
        speaker_id: int = 0,
        default_speaker_id: int | None = None,
    ):
        # voices: language ("bn"/"en") -> (onnx_path, onnx_json_path)
        self.voices = {k.lower(): (Path(v[0]), Path(v[1])) for k, v in voices.items()}
        self.speaker_id = speaker_id if default_speaker_id is None else default_speaker_id
        self._loaded: dict[str, object] = {}

    def _voice_for(self, language: str):
        lang = (language or "").lower()
        key = next((k for k in (lang, lang[:2], "bn_BD" if lang.startswith("bn") else "",
                                "en_US" if lang.startswith("en") else "")
                    if k and k.lower() in self.voices), None)
        if key is None:
            hint = _MODEL_HINT.get(lang[:2], "POST /api/models/piper-bn-google-medium/download")
            raise RuntimeError(
                f"no Piper voice configured for language {language!r} — download via {hint}")
        onnx, cfg = self.voices[key.lower()]
        if not onnx.exists():
            hint = _MODEL_HINT.get(lang[:2], _MODEL_HINT["bn"])
            raise RuntimeError(f"Piper voice file missing: {onnx} — download via {hint}")
        if key.lower() not in self._loaded:
            PiperVoice, _ = _load_piper()
            self._loaded[key.lower()] = PiperVoice.load(str(onnx), str(cfg))
        return self._loaded[key.lower()]

    @staticmethod
    def _speaker_for(voice: str, default: int) -> int:
        if voice and voice != "default":
            try:
                return int(voice)
            except ValueError:
                return default
        return default

    def _synthesize_sync(self, text: str, language: str, voice: str,
                         speed: float | None) -> bytes:
        if not (text or "").strip():
            raise ValueError("text must not be empty")
        piper_voice = self._voice_for(language)
        _, SynthesisConfig = _load_piper()
        syn = SynthesisConfig(
            speaker_id=self._speaker_for(voice, self.speaker_id),
            length_scale=(1.0 / speed) if speed else None,
        )
        chunks = chunk_text(text, max_chars=400)
        frames: list[bytes] = []
        params = None
        for chunk in chunks:
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                piper_voice.synthesize_wav(chunk, wf, syn_config=syn)
            with wave.open(io.BytesIO(buf.getvalue()), "rb") as rf:
                if params is None:
                    params = rf.getparams()
                frames.append(rf.readframes(rf.getnframes()))
        out = io.BytesIO()
        with wave.open(out, "wb") as wf:
            wf.setparams(params)  # type: ignore[arg-type]
            for fr in frames:
                wf.writeframes(fr)
        return out.getvalue()
