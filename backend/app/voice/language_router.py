"""Script-based language routing for mixed Bengali/English text.

Bengali block is U+0980–U+09FF; Latin letters are A-Z/a-z.  Proportions
of those two character classes decide bn / en / mixed.
"""
from __future__ import annotations

_BN_LO, _BN_HI = "\u0980", "\u09ff"


def _counts(text: str) -> tuple[int, int]:
    bn = sum(1 for ch in text if _BN_LO <= ch <= _BN_HI)
    latin = sum(1 for ch in text if ("a" <= ch <= "z") or ("A" <= ch <= "Z"))
    return bn, latin


def detect_language(text: str) -> str:
    """Return "bn", "en" or "mixed" for ``text``."""
    bn, latin = _counts(text or "")
    if bn == 0 and latin == 0:
        return "en"
    if latin == 0:
        return "bn"
    if bn == 0:
        return "en"
    ratio = bn / (bn + latin)
    if ratio >= 0.5:
        return "bn"
    if ratio <= 0.2:
        return "en"
    return "mixed"


def _normalize(lang: str | None) -> str | None:
    if not lang:
        return None
    low = lang.strip().lower()
    if low in ("bn", "bangla", "bengali", "bn_bd", "bn-bd"):
        return "bn"
    if low in ("en", "english", "en_us", "en-us"):
        return "en"
    return low[:2] if len(low) >= 2 else low


def pick_tts_language(text: str, preferred: str | None = None) -> str:
    """Choose the TTS language ("bn"/"en") for ``text``.

    An explicit preferred language wins.  For "mixed" script text the
    dominant script (with a Bengali lean, since en text is routinely
    transcribed inside Bengali sentences) decides.
    """
    pref = _normalize(preferred)
    if pref in ("bn", "en"):
        return pref
    detected = detect_language(text)
    if detected in ("bn", "en"):
        return detected
    bn, latin = _counts(text or "")
    return "bn" if bn * 2 >= latin else "en"
