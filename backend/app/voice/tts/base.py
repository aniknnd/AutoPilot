"""TTS provider interface + sentence chunking helper."""
from __future__ import annotations

import asyncio
import re
from abc import ABC, abstractmethod

_SENTENCE_END = re.compile(r"(?<=[.!?।\n])\s+")


def chunk_text(text: str, max_chars: int = 400) -> list[str]:
    """Split text into sentence chunks of at most ``max_chars`` characters.

    Sentences are split on ., !, ? and the Bengali danda (।).  Longer
    sentences are hard-split at word boundaries.
    """
    text = (text or "").strip()
    if not text:
        return []
    pieces: list[str] = []
    for sent in _SENTENCE_END.split(text):
        sent = sent.strip()
        if not sent:
            continue
        while len(sent) > max_chars:
            cut = sent.rfind(" ", 0, max_chars)
            if cut <= 0:
                cut = max_chars
            pieces.append(sent[:cut].strip())
            sent = sent[cut:].strip()
        if sent:
            pieces.append(sent)
    return pieces or [text[:max_chars]]


class TTSProvider(ABC):
    """Async text-to-speech returning WAV bytes."""

    engine_name = "base"

    async def synthesize(
        self,
        text: str,
        language: str,
        voice: str = "default",
        speed: float | None = None,
    ) -> bytes:
        return await asyncio.to_thread(
            self._synthesize_sync, text, language, voice, speed)

    @abstractmethod
    def _synthesize_sync(
        self, text: str, language: str, voice: str, speed: float | None
    ) -> bytes:
        raise NotImplementedError
