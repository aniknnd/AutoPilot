"""Phase 4 tests: language router, energy VAD, wav helpers, voice API
status, plus integration checks (skipped unless models are installed):
Piper bn+en produce non-silent wav; closed loop Piper(en) -> Whisper.
"""
from __future__ import annotations

import io
import wave

import numpy as np
import pytest

from app.config import settings
from app.voice.audio import load_wav_samples, wav_bytes_to_clip
from app.voice.language_router import detect_language, pick_tts_language
from app.voice.vad import SpeechActivityDetector


def test_detect_language_bn():
    assert detect_language("আমি ভালো আছি") == "bn"


def test_detect_language_en():
    assert detect_language("Hello world, how are you?") == "en"


def test_detect_language_mixed():
    assert detect_language("আমি hello বলছি today") == "mixed"


def test_pick_tts_language():
    assert pick_tts_language("আমি ভালো আছি") == "bn"
    assert pick_tts_language("Hello world") == "en"
    assert pick_tts_language("Hello world", "bn") == "bn"  # explicit wins
    assert pick_tts_language("আমি hello", "en") == "en"


def test_energy_vad_silence():
    vad = SpeechActivityDetector.__new__(SpeechActivityDetector)
    vad.engine = "energy"
    vad._session = None
    vad.model_path = None
    silence = np.zeros(16000, dtype=np.float32)
    assert vad.timestamps(silence) == []


def test_energy_vad_burst():
    vad = SpeechActivityDetector.__new__(SpeechActivityDetector)
    vad.engine = "energy"
    vad._session = None
    vad.model_path = None
    t = np.arange(16000) / 16000.0
    samples = np.zeros(16000, dtype=np.float32)
    samples[8000:12000] = (0.3 * np.sin(2 * np.pi * 220 * t[8000:12000])).astype(np.float32)
    segs = vad.timestamps(samples)
    assert segs, "expected a speech segment around the sine burst"
    start, end = segs[0]
    assert 0.3 < start < 0.6 and 0.6 < end < 0.9


def test_wav_roundtrip():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        frames = (0.2 * 32767 * np.sin(2 * np.pi * 440 *
                                       np.arange(16000) / 16000)).astype(np.int16)
        wf.writeframes(frames.tobytes())
    clip, sr = wav_bytes_to_clip(buf.getvalue())
    assert sr == 16000 and len(clip) == 16000
    assert float(np.sqrt(np.mean(np.square(clip)))) > 0.05


def test_load_wav_samples(tmp_path):
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(np.zeros(8000, dtype=np.int16).tobytes())
    samples, sr = load_wav_samples(path)
    assert sr == 16000 and len(samples) == 8000


def _models_dir():
    return settings.models_dir


def _piper_voices():
    base = _models_dir()
    bn = (base / "tts" / "bangla" / "bn_BD-google-medium.onnx",
          base / "tts" / "bangla" / "bn_BD-google-medium.onnx.json")
    en = (base / "tts" / "english" / "en_US-lessac-medium.onnx",
          base / "tts" / "english" / "en_US-lessac-medium.onnx.json")
    voices = {}
    if bn[0].exists():
        voices["bn"] = bn
    if en[0].exists():
        voices["en"] = en
    return voices


def _wav_stats(wav_bytes: bytes):
    samples, sr = wav_bytes_to_clip(wav_bytes)
    rms = float(np.sqrt(np.mean(np.square(samples)))) if len(samples) else 0.0
    return rms, len(samples) / sr


@pytest.mark.asyncio
async def test_piper_synth_non_silent():
    voices = _piper_voices()
    if not voices:
        pytest.skip("no Piper voices installed (download via /api/models)")
    from app.voice.tts.piper import PiperTTSProvider

    provider = PiperTTSProvider(voices)
    cases = []
    if "bn" in voices:
        cases.append(("bn", "আমি ভালো আছি।"))
    if "en" in voices:
        cases.append(("en", "Hello world, this is a test."))
    for lang, text in cases:
        wav_bytes = await provider.synthesize(text, lang)
        rms, dur = _wav_stats(wav_bytes)
        assert rms > 0.001, (lang, rms)
        assert dur > 0.3, (lang, dur)


@pytest.mark.asyncio
async def test_closed_loop_piper_en_to_whisper():
    voices = _piper_voices()
    whisper_dir = _models_dir() / "stt" / "whisper"
    model_bin = whisper_dir / "model.bin"
    if ("en" not in voices or not model_bin.exists()
            or model_bin.stat().st_size != 483546902):
        pytest.skip("Piper en voice and/or whisper-small not fully installed")
    import tempfile
    from pathlib import Path

    from app.voice.stt.whisper import WhisperAdapter
    from app.voice.tts.piper import PiperTTSProvider

    provider = PiperTTSProvider(voices)
    wav_bytes = await provider.synthesize("Hello world", "en")
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as fh:
        fh.write(wav_bytes)
        path = fh.name
    try:
        result = await WhisperAdapter(whisper_dir).transcribe(Path(path), "en")
        assert "hello" in result.text.lower()
    finally:
        Path(path).unlink(missing_ok=True)


def test_voice_status_api(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import voice as voice_api
    from app.config import Settings

    app = FastAPI()
    app.state.settings = Settings(data_dir=tmp_path)
    app.include_router(voice_api.router, prefix="/api")
    with TestClient(app) as client:
        r = client.get("/api/voice/status")
        assert r.status_code == 200
        body = r.json()
        assert body["stt"] == {"whisper": False, "bangla_asr": False}
        assert body["tts"]["piper_bn"] is False
        assert body["vad"] in ("energy", "silero")


def test_auto_transcription_uses_one_pass_even_when_bangla_model_is_installed(
        tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import voice
    from app.config import Settings
    from app.voice.stt.base import TranscribeResult

    whisper_dir = tmp_path / "whisper"
    bangla_dir = tmp_path / "bangla"
    whisper_dir.mkdir()
    bangla_dir.mkdir()
    wav_path = tmp_path / "decoded.wav"
    wav_path.write_bytes(b"wav")
    calls = []

    class FakeVad:
        engine = "energy"

        def timestamps(self, samples, sr):
            return []

    class FakeAdapter:
        async def transcribe(self, audio_path, language):
            calls.append((audio_path, language))
            return TranscribeResult(
                text="আমি ভালো আছি", language="bn", duration_s=1.0,
                engine="whisper-small")

    class FakeManager:
        models_dir = tmp_path

    app = FastAPI()
    app.state.settings = Settings(data_dir=tmp_path)
    app.include_router(voice.router, prefix="/api")
    monkeypatch.setattr(voice, "_manager", lambda request: FakeManager())
    monkeypatch.setattr(
        voice, "_model_dir",
        lambda manager, model_id: {
            "whisper-small": whisper_dir,
            "bangla-asr-ct2": bangla_dir,
        }.get(model_id))
    monkeypatch.setattr(voice, "_vad_for", lambda manager: FakeVad())
    monkeypatch.setattr(voice, "_prefer_bangla", lambda request: False)
    monkeypatch.setattr(voice.voice_audio, "decode_to_wav16k", lambda path: wav_path)
    monkeypatch.setattr(
        voice.voice_audio, "load_wav_samples",
        lambda path: (np.zeros(16000, dtype=np.float32), 16000))
    monkeypatch.setattr(voice, "_get_adapter", lambda kind, path: FakeAdapter())

    with TestClient(app) as client:
        response = client.post(
            "/api/voice/transcribe",
            files={"audio": ("utterance.wav", b"recording", "audio/wav")})

    assert response.status_code == 200, response.text
    assert response.json()["text"] == "আমি ভালো আছি"
    assert len(calls) == 1
    assert calls[0][1] is None
