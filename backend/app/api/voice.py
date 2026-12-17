"""Voice endpoints (Phase 4): transcribe + synthesize + status.

Mounted by main.py under /api (lead integrates):
  POST /api/voice/transcribe   (multipart: audio file, optional language)
  POST /api/voice/synthesize   {text, language?, voice?, speed?} -> audio/wav
  GET  /api/voice/status       installed STT/TTS models + VAD engine

Transcription routing: explicit bn (or settings stt_prefer_bangla) ->
BanglaASR; explicit en -> Whisper; auto -> Whisper detect, and if it
detects Bengali, keep the Whisper result rather than running a second,
slower transcription pass. If Whisper is unavailable, auto uses BanglaASR
when that model is installed.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from app.config import settings
from app.models.manager import ModelManager, get_manager
from app.models.registry import get_spec
from app.voice import audio as voice_audio
from app.voice.language_router import pick_tts_language
from app.voice.vad import SpeechActivityDetector

router = APIRouter(tags=["voice"])

_managers: dict[str, ModelManager] = {}
_adapters: dict[str, object] = {}


def _cfg(request: Request):
    cfg = getattr(getattr(request, "app", None), "state", None)
    return getattr(cfg, "settings", None) if cfg is not None else None


def _manager(request: Request) -> ModelManager:
    cfg = _cfg(request)
    models_dir = Path(cfg.models_dir) if cfg is not None else settings.models_dir
    key = str(models_dir)
    if key not in _managers:
        _managers[key] = get_manager(models_dir)
    return _managers[key]


def _data_dir(request: Request) -> Path:
    cfg = _cfg(request)
    return Path(cfg.data_dir) if cfg is not None else settings.data_dir


def _model_dir(mgr: ModelManager, model_id: str) -> Path | None:
    """Installed model dir, or None (resolved via ModelManager status)."""
    if not mgr.is_installed(model_id):
        return None
    return mgr.dest_dir(get_spec(model_id))


def _prefer_bangla(request: Request) -> bool:
    cfg = _cfg(request)
    if cfg is not None and getattr(cfg, "stt_prefer_bangla", False):
        return True
    return os.environ.get("BHAI_STT_PREFER_BANGLA", "").lower() in ("1", "true", "yes")


def _norm_lang(language: str | None) -> str | None:
    if not language:
        return None
    low = language.strip().lower()
    if low in ("bn", "bangla", "bengali", "bn_bd", "bn-bd"):
        return "bn"
    if low in ("en", "english", "en_us", "en-us"):
        return "en"
    return low[:2]


def _get_adapter(kind: str, model_dir: Path):
    key = f"{kind}:{model_dir}"
    if key not in _adapters:
        if kind == "bangla":
            from app.voice.stt.bangla_asr import BanglaASRAdapter

            _adapters[key] = BanglaASRAdapter(model_dir)
        else:
            from app.voice.stt.whisper import WhisperAdapter

            _adapters[key] = WhisperAdapter(model_dir)
    return _adapters[key]


def _vad_for(mgr: ModelManager) -> SpeechActivityDetector:
    silero = _model_dir(mgr, "silero-vad")
    return SpeechActivityDetector(silero / "silero_vad.onnx" if silero else None)


class SynthesizeRequest(BaseModel):
    text: str
    language: str | None = None
    voice: str | None = None
    speed: float | None = None


@router.get("/voice/status")
async def voice_status(request: Request) -> dict:
    mgr = _manager(request)
    statuses = mgr.status_all()
    vad = _vad_for(mgr)
    return {
        "stt": {
            "whisper": statuses["whisper-small"]["state"] == "installed",
            "bangla_asr": statuses["bangla-asr-ct2"]["state"] == "installed",
        },
        "tts": {
            "piper_bn": statuses["piper-bn-google-medium"]["state"] == "installed",
            "piper_en": statuses["piper-en-lessac-medium"]["state"] == "installed",
            "indicf5": statuses["indicf5"]["state"] == "installed",
            "qwen3": statuses["qwen3-tts-0.6b"]["state"] == "installed",
        },
        "vad": vad.engine,
        "models_dir": str(mgr.models_dir),
    }


@router.post("/voice/transcribe")
async def transcribe(
    request: Request,
    audio: UploadFile = File(...),
    language: str | None = Form(None),
) -> dict:
    mgr = _manager(request)
    suffix = Path(audio.filename or "audio.wav").suffix or ".wav"
    tmp_in = None
    wav_path = None
    try:
        data = await audio.read()
        fd, name = tempfile.mkstemp(suffix=suffix, prefix="bhai-upload-")
        tmp_in = Path(name)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        wav_path = voice_audio.decode_to_wav16k(tmp_in)
        samples, sr = voice_audio.load_wav_samples(wav_path)
        vad = _vad_for(mgr)
        segments = vad.timestamps(samples, sr)
        duration_s = len(samples) / sr if sr else 0.0

        req_lang = _norm_lang(language)
        bangla_dir = _model_dir(mgr, "bangla-asr-ct2")
        whisper_dir = _model_dir(mgr, "whisper-small")

        def _need(model_id: str, label: str) -> None:
            raise HTTPException(
                503, f"{label} model not installed — download via "
                     f"POST /api/models/{model_id}/download")

        result = None
        if req_lang == "bn" or (_prefer_bangla(request) and bangla_dir is not None):
            if bangla_dir is None:
                _need("bangla-asr-ct2", "Bangla ASR")
            result = await _get_adapter("bangla", bangla_dir).transcribe(wav_path, "bn")
        elif req_lang == "en":
            if whisper_dir is None:
                _need("whisper-small", "Whisper")
            result = await _get_adapter("whisper", whisper_dir).transcribe(wav_path, "en")
        elif req_lang:  # other explicit code -> whisper with that language
            if whisper_dir is None:
                _need("whisper-small", "Whisper")
            result = await _get_adapter("whisper", whisper_dir).transcribe(wav_path, req_lang)
        else:  # auto-detect; use one model pass for the fast path
            if whisper_dir is None:
                if bangla_dir is not None:
                    result = await _get_adapter("bangla", bangla_dir).transcribe(wav_path, "bn")
                else:
                    _need("whisper-small", "Whisper")
            else:
                result = await _get_adapter("whisper", whisper_dir).transcribe(wav_path, None)

        return {
            "text": result.text,
            "language": result.language,
            "engine": result.engine,
            "duration_s": result.duration_s or duration_s,
            "vad": {"engine": vad.engine, "speech_segments": segments},
        }
    except HTTPException:
        raise
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    finally:
        if tmp_in is not None:
            tmp_in.unlink(missing_ok=True)
        if wav_path is not None:
            Path(wav_path).unlink(missing_ok=True)


@router.post("/voice/synthesize")
async def synthesize(body: SynthesizeRequest, request: Request) -> Response:
    if not (body.text or "").strip():
        raise HTTPException(422, "text must not be empty")
    mgr = _manager(request)
    language = pick_tts_language(body.text, body.language)
    voice = body.voice or "default"

    cache_dir = _data_dir(request) / "tts-cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(
        f"{body.text}|{language}|{voice}|{body.speed}".encode()).hexdigest()
    cache_path = cache_dir / f"{key}.wav"
    if cache_path.exists():
        return Response(content=cache_path.read_bytes(), media_type="audio/wav")

    try:
        wav_bytes = await _synthesize(mgr, body.text, language, voice, body.speed)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    cache_path.write_bytes(wav_bytes)
    return Response(content=wav_bytes, media_type="audio/wav")


async def _synthesize(mgr: ModelManager, text: str, language: str,
                      voice: str, speed: float | None) -> bytes:
    if voice == "indicf5":
        from app.voice.tts.indicf5 import IndicF5TTSProvider

        d = _model_dir(mgr, "indicf5")
        if d is None:
            raise RuntimeError(
                "IndicF5 model not installed (gated repo: needs HF_TOKEN) — "
                "download via POST /api/models/indicf5/download")
        provider = IndicF5TTSProvider(d)
        return await provider.synthesize(text, language, voice, speed)
    if voice in ("qwen", "qwen3", "qwen3-tts") and language == "en":
        from app.voice.tts.qwen import QwenTTSProvider

        d = _model_dir(mgr, "qwen3-tts-0.6b")
        if d is None:
            raise RuntimeError(
                "Qwen3-TTS model not installed — download via "
                "POST /api/models/qwen3-tts-0.6b/download")
        provider = QwenTTSProvider(d)
        return await provider.synthesize(text, language, voice, speed)

    from app.voice.tts.piper import PiperTTSProvider

    voices: dict[str, tuple[Path, Path]] = {}
    bn_dir = _model_dir(mgr, "piper-bn-google-medium")
    if bn_dir is not None:
        voices["bn"] = (bn_dir / "bn_BD-google-medium.onnx",
                        bn_dir / "bn_BD-google-medium.onnx.json")
    en_dir = _model_dir(mgr, "piper-en-lessac-medium")
    if en_dir is not None:
        voices["en"] = (en_dir / "en_US-lessac-medium.onnx",
                        en_dir / "en_US-lessac-medium.onnx.json")
    provider = PiperTTSProvider(voices)
    return await provider.synthesize(text, language, voice, speed)
