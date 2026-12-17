"""Permission levels + pending-approval flow (Phase 6 computer control).

Levels:
  LOW    — auto-allowed (still blocked while emergency-stopped).
  MEDIUM — auto-allowed only while a session grant is active; otherwise a
           pending approval is created and check() awaits the user's decision.
  HIGH   — always requires an explicit per-action approval.

Usage:
    manager = get_permission_manager()
    await manager.check("high", "Delete file", detail="/home/x/old.txt")

The awaiting check() raises PermissionDenied when denied, timed out, or
emergency-stopped. Approvals are resolved from the API layer via
approve()/deny() using the id created by create_pending().
"""
from __future__ import annotations

import asyncio
import time
import uuid
from enum import Enum


class PermissionLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

    @classmethod
    def coerce(cls, value) -> "PermissionLevel":
        if isinstance(value, cls):
            return value
        return cls(str(value).lower())


# Convenient module-level aliases matching the spec naming.
LOW = PermissionLevel.LOW
MEDIUM = PermissionLevel.MEDIUM
HIGH = PermissionLevel.HIGH


class PermissionDenied(RuntimeError):
    """Raised when an action is denied / emergency-stopped / timed out."""


class ApprovalRequired(RuntimeError):
    """Internal signalling: an approval is pending (carries approval_id)."""

    def __init__(self, approval_id: str, level: PermissionLevel, description: str):
        super().__init__(
            f"approval required ({level.value}) for: {description} [{approval_id}]")
        self.approval_id = approval_id
        self.level = level
        self.description = description


class PermissionManager:
    def __init__(self) -> None:
        self._session_grant_medium = False
        self._stopped = False
        self.pending: dict[str, dict] = {}  # id -> record (future, ...)

    # -- introspection ------------------------------------------------------
    @property
    def emergency_stopped(self) -> bool:
        return self._stopped

    @property
    def session_grant_medium(self) -> bool:
        return self._session_grant_medium

    def grant_medium(self, granted: bool) -> None:
        self._session_grant_medium = bool(granted)

    # Alias used by some callers.
    def set_session_grant(self, granted: bool) -> None:
        self.grant_medium(granted)

    def pending_list(self) -> list[dict]:
        return [
            {k: v for k, v in rec.items() if k != "future"}
            for rec in self.pending.values()
        ]

    # -- pending approvals ----------------------------------------------------
    def create_pending(self, level, action_desc: str, detail: str = "") -> tuple[str, asyncio.Future]:
        level = PermissionLevel.coerce(level)
        approval_id = uuid.uuid4().hex
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self.pending[approval_id] = {
            "id": approval_id,
            "level": level.value,
            "description": action_desc,
            "detail": detail,
            "future": future,
            "created_at": time.time(),
        }
        return approval_id, future

    def _resolve(self, approval_id: str, granted: bool) -> bool:
        rec = self.pending.pop(approval_id, None)
        if rec is None:
            return False
        fut = rec["future"]
        if not fut.done():
            fut.set_result(bool(granted))
        return True

    def approve(self, approval_id: str) -> bool:
        return self._resolve(approval_id, True)

    def deny(self, approval_id: str) -> bool:
        return self._resolve(approval_id, False)

    async def wait_for_approval(self, approval_id: str, timeout: float | None = None) -> bool:
        rec = self.pending.get(approval_id)
        if rec is None:
            raise PermissionDenied(f"unknown approval id: {approval_id}")
        fut = rec["future"]
        try:
            if timeout is not None:
                granted = await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
            else:
                granted = await asyncio.shield(fut)
        except asyncio.TimeoutError:
            self.pending.pop(approval_id, None)
            raise PermissionDenied("approval timed out") from None
        finally:
            self.pending.pop(approval_id, None)
        if self._stopped:
            raise PermissionDenied("emergency stop is active")
        if not granted:
            raise PermissionDenied("action denied by user")
        return True

    # -- main gate --------------------------------------------------------------
    async def check(self, level, action_desc: str, detail: str = "",
                    timeout: float | None = None) -> bool:
        """Return True when allowed; raise PermissionDenied otherwise.

        MEDIUM/HIGH without a grant create a pending approval and await it.
        """
        level = PermissionLevel.coerce(level)
        if self._stopped:
            raise PermissionDenied("emergency stop is active")
        if level is PermissionLevel.LOW:
            return True
        if level is PermissionLevel.MEDIUM and self._session_grant_medium:
            return True
        approval_id, _fut = self.create_pending(level, action_desc, detail)
        try:
            await self.wait_for_approval(approval_id, timeout=timeout)
        except PermissionDenied:
            raise
        except asyncio.CancelledError:
            self.pending.pop(approval_id, None)
            raise
        return True

    def needs_approval(self, level) -> bool:
        """True if check() would block awaiting a user decision right now."""
        level = PermissionLevel.coerce(level)
        if level is PermissionLevel.LOW:
            return False
        if level is PermissionLevel.MEDIUM and self._session_grant_medium:
            return False
        return True

    # -- emergency stop -----------------------------------------------------------
    def emergency_stop(self) -> None:
        self._stopped = True
        for approval_id in list(self.pending):
            self._resolve(approval_id, False)

    # Spec alias.
    deny_all = emergency_stop

    def reset(self) -> None:
        self._stopped = False


_manager: PermissionManager | None = None


def get_permission_manager() -> PermissionManager:
    global _manager
    if _manager is None:
        _manager = PermissionManager()
    return _manager
