"""STT adapter interface."""
from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass
class TranscribeResult:
    text: str
    language: str
    duration_s: float
    engine: str


class STTAdapter(ABC):
    """Async transcription; blocking inference runs via asyncio.to_thread."""

    engine_name = "base"

    async def transcribe(
        self, audio_path: str | Path, language: str | None = None
    ) -> TranscribeResult:
        return await asyncio.to_thread(
            self._transcribe_sync, str(audio_path), language)

    @abstractmethod
    def _transcribe_sync(
        self, audio_path: str, language: str | None
    ) -> TranscribeResult:
        raise NotImplementedError
