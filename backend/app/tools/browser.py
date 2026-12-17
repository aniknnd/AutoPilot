"""Browser tool (Phase 7): open a URL with the system handler (MEDIUM, caller-gated)."""
from __future__ import annotations

import asyncio
import shutil
from urllib.parse import urlparse


def validate_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ValueError("url must be a non-empty string")
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"only http/https URLs with a host are allowed: {url!r}")
    return url.strip()


async def open_url(url: str) -> dict:
    url = validate_url(url)
    opener = shutil.which("xdg-open")
    if not opener:
        raise RuntimeError("xdg-open not found; cannot open URL")
    proc = await asyncio.create_subprocess_exec(
        opener, url,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    return {"url": url, "launcher": opener, "pid": proc.pid}
