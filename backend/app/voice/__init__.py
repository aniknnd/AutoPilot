"""Voice package (Phase 4): VAD, language routing, STT/TTS adapters.

Pipeline: uploaded audio -> ffmpeg decode to 16k mono wav -> VAD
(Silero ONNX, energy fallback) -> faster-whisper STT (multilingual
small or the Bangla fine-tune) ; text -> language router -> Piper
(offline ONNX) / optional Qwen3-TTS / IndicF5 providers.
"""
from app.voice.language_router import detect_language, pick_tts_language
from app.voice.vad import SpeechActivityDetector

__all__ = ["SpeechActivityDetector", "detect_language", "pick_tts_language"]
