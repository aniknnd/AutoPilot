"""Resumable, verified file download (httpx streaming + HTTP Range).

Downloads land in ``<dest>.part`` and are atomically renamed on success
after sha256 verification, so an interrupted download can resume.
Redirects (Hugging Face resolve -> CDN) are followed by httpx.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Awaitable, Callable

import httpx

from app.models.verifier import verify_file

ProgressCb = Callable[[int, int], Awaitable[None] | None]
_CHUNK = 1024 * 256


async def _emit(cb: ProgressCb | None, downloaded: int, total: int) -> None:
    if cb is None:
        return
    result = cb(downloaded, total)
    if result is not None:
        await result


def _gated_error(url: str, status: int) -> RuntimeError:
    return RuntimeError(
        f"download of {url} rejected (HTTP {status}): this model is gated on "
        "Hugging Face — set HF_TOKEN to a token that has been granted access "
        "to the repo, then retry")


async def download_file(
    url: str,
    dest: str | Path,
    *,
    expected_sha256: str = "",
    expected_size: int = 0,
    model_id: str = "",
    headers: dict[str, str] | None = None,
    on_progress: ProgressCb | None = None,
    client: httpx.AsyncClient | None = None,
    timeout: float = 120.0,
) -> Path:
    """Download ``url`` to ``dest`` with resume + sha256 verification.

    ``on_progress(downloaded, total)`` may be sync or async; ``total`` falls
    back to ``expected_size`` when the server sends no Content-Length.
    Returns the final dest path. Raises RuntimeError on HTTP/gated/hash
    failures, httpx errors propagate otherwise.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = Path(str(dest) + ".part")

    own_client = client is None
    if client is None:
        client = httpx.AsyncClient(follow_redirects=True, timeout=timeout)
    try:
        have = part.stat().st_size if part.exists() else 0
        req_headers = dict(headers or {})
        if have and expected_size and have >= expected_size:
            have = 0  # stale/oversized .part: restart cleanly
            part.unlink(missing_ok=True)
        if have:
            req_headers["Range"] = f"bytes={have}-"

        async with client.stream("GET", url, headers=req_headers) as resp:
            if resp.status_code in (401, 403):
                raise _gated_error(url, resp.status_code)
            if resp.status_code == 416 and have:  # range unsatisfiable: .part complete?
                pass
            elif resp.status_code == 200:
                have = 0  # server ignored Range: restart from scratch
            elif resp.status_code != 206:
                resp.raise_for_status()

            total = expected_size
            clen = resp.headers.get("content-length")
            if clen:
                total = have + int(clen) if resp.status_code == 206 else int(clen)

            mode = "ab" if (have and resp.status_code == 206) else "wb"
            downloaded = have if mode == "ab" else 0
            with open(part, mode) as fh:
                async for chunk in resp.aiter_bytes(_CHUNK):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    downloaded += len(chunk)
                    await _emit(on_progress, downloaded, total)
    finally:
        if own_client:
            await client.aclose()

    if expected_size and part.stat().st_size != expected_size:
        raise RuntimeError(
            f"size mismatch for {model_id or dest.name}: "
            f"expected {expected_size} bytes, got {part.stat().st_size}")
    verify_file(part, expected_sha256)  # raises ValueError on mismatch
    os.replace(part, dest)
    return dest
