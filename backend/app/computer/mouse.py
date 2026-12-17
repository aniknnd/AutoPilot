"""Mouse helpers. Permission checks happen here when a manager is passed;
API/agent layers normally check first and call the backend directly."""
from __future__ import annotations

import asyncio

from app.computer import linux_backend
from app.security.approvals import MEDIUM


def move_sync(x: int, y: int, backend=None) -> dict:
    return (backend or linux_backend.get_backend()).move(int(x), int(y))


def click_sync(x: int, y: int, button: int = 1, backend=None) -> dict:
    return (backend or linux_backend.get_backend()).click(int(x), int(y), int(button))


def scroll_sync(x: int, y: int, direction: str = "down", steps: int = 3, backend=None) -> dict:
    return (backend or linux_backend.get_backend()).scroll(
        int(x), int(y), str(direction), int(steps))


async def click_at(permission_manager, x: int, y: int, button: int = 1, backend=None) -> dict:
    if permission_manager is not None:
        await permission_manager.check(MEDIUM, "Click mouse", detail=f"({x},{y}) button={button}")
    return await asyncio.to_thread(click_sync, x, y, button, backend)


async def move_at(permission_manager, x: int, y: int, backend=None) -> dict:
    if permission_manager is not None:
        await permission_manager.check(MEDIUM, "Move mouse", detail=f"({x},{y})")
    return await asyncio.to_thread(move_sync, x, y, backend)


async def scroll_at(permission_manager, x: int, y: int, direction: str = "down",
                    steps: int = 3, backend=None) -> dict:
    if permission_manager is not None:
        await permission_manager.check(
            MEDIUM, "Scroll", detail=f"({x},{y}) {direction} x{steps}")
    return await asyncio.to_thread(scroll_sync, x, y, direction, steps, backend)
