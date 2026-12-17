"""PermissionManager: LOW auto-allow, MEDIUM/HIGH pending approvals, emergency stop."""
from __future__ import annotations

import asyncio

import pytest

from app.security.approvals import (
    HIGH, LOW, MEDIUM, PermissionDenied, PermissionManager,
)


def test_low_auto_allow():
    async def scenario():
        m = PermissionManager()
        assert await m.check(LOW, "read screen") is True
        assert await m.check("low", "list files") is True
        assert not m.pending
    asyncio.run(scenario())


def test_medium_session_grant_allows():
    async def scenario():
        m = PermissionManager()
        m.grant_medium(True)
        assert await m.check(MEDIUM, "click") is True
        assert not m.pending
    asyncio.run(scenario())


def test_medium_requires_approval_then_approve():
    async def scenario():
        m = PermissionManager()
        task = asyncio.create_task(m.check(MEDIUM, "click button"))
        await asyncio.sleep(0.05)
        assert len(m.pending) == 1
        (approval_id, rec), = m.pending.items()
        assert rec["level"] == "medium"
        assert not task.done()
        m.approve(approval_id)
        assert await asyncio.wait_for(task, timeout=5) is True
        assert not m.pending
    asyncio.run(scenario())


def test_high_always_pending_even_with_grant():
    async def scenario():
        m = PermissionManager()
        m.grant_medium(True)
        task = asyncio.create_task(m.check(HIGH, "delete file"))
        await asyncio.sleep(0.05)
        assert len(m.pending) == 1
        (approval_id, _rec), = m.pending.items()
        m.approve(approval_id)
        assert await asyncio.wait_for(task, timeout=5) is True
    asyncio.run(scenario())


def test_deny_raises_permission_denied():
    async def scenario():
        m = PermissionManager()
        task = asyncio.create_task(m.check(HIGH, "run terminal"))
        await asyncio.sleep(0.05)
        (approval_id, _rec), = m.pending.items()
        m.deny(approval_id)
        with pytest.raises(PermissionDenied):
            await task
    asyncio.run(scenario())


def test_emergency_stop_denies_pending_and_blocks_low_until_reset():
    async def scenario():
        m = PermissionManager()
        task = asyncio.create_task(m.check(MEDIUM, "click"))
        await asyncio.sleep(0.05)
        assert len(m.pending) == 1
        m.emergency_stop()
        with pytest.raises(PermissionDenied):
            await asyncio.wait_for(task, timeout=5)
        assert m.emergency_stopped
        with pytest.raises(PermissionDenied):
            await m.check(LOW, "read screen")
        m.reset()
        assert await m.check(LOW, "read screen") is True
    asyncio.run(scenario())


def test_approval_timeout():
    async def scenario():
        m = PermissionManager()
        with pytest.raises(PermissionDenied):
            await m.check(HIGH, "delete", timeout=0.1)
        assert not m.pending
    asyncio.run(scenario())
