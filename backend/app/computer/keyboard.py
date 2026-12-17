"""Keyboard helpers (X11 XTest typing). Permission checks at caller layer."""
from __future__ import annotations

import asyncio

from app.computer import linux_backend
from app.security.approvals import MEDIUM


def type_sync(text: str, backend=None) -> dict:
    return (backend or linux_backend.get_backend()).type_text(str(text))


async def type_text(permission_manager, text: str, backend=None) -> dict:
    if permission_manager is not None:
        await permission_manager.check(
            MEDIUM, "Type text", detail=str(text)[:80])
    return await asyncio.to_thread(type_sync, text, backend)
