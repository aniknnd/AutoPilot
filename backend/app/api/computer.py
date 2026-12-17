"""Computer control endpoints (Phase 6).

Router prefix /computer (mounted under /api by main.py). Actions that need
approval do NOT block the HTTP request: the endpoint creates a pending
approval, spawns the action as a background task awaiting it, and returns
{approval_id, action_id, status: "pending"} immediately. Poll
GET /approvals/{approval_id} for the outcome; resolve with
POST /approvals/{id}/approve|deny.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.agent.executor import ToolExecutor, tool_level_for
from app.computer import accessibility
from app.computer.window_manager import WindowManager
from app.security.approvals import (
    PermissionDenied, PermissionLevel, get_permission_manager,
)

router = APIRouter(prefix="/computer", tags=["computer"])

# action name -> executor tool name
ACTION_TO_TOOL = {
    "list_windows": "list_windows",
    "find_elements": None,  # read-only, no executor tool
    "click_element": "click_element",
    "click": "click_element",
    "move_mouse": "move_mouse",
    "click_mouse": "click_mouse",
    "set_text": "type_into",
    "type_into": "type_into",
    "type_text": "type_into",
    "get_text": None,
    "focus_window": "list_windows",
    "activate": "list_windows",
    "open_application": "open_application",
    "open_url": "open_url",
    "run_terminal": "run_terminal",
    "write_file": "write_file",
    "delete_path": "delete_path",
    "read_screen": "read_screen",
}

_actions: dict[str, dict] = {}       # action_id -> record
_by_approval: dict[str, str] = {}    # approval_id -> action_id


def _manager() -> Any:
    return get_permission_manager()


def _record_view(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if k != "task"}


@router.get("/status")
async def computer_status() -> dict:
    manager = _manager()
    return {
        "emergency_stopped": manager.emergency_stopped,
        "session_medium_granted": manager.session_grant_medium,
        "pending": manager.pending_list(),
    }


@router.get("/windows")
async def computer_windows() -> dict:
    return await WindowManager().list_windows()


@router.get("/elements")
async def computer_elements(q: str = "", role: str = "") -> list:
    try:
        return await accessibility.find_elements({"name": q, "role": role}, limit=50)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


class ActionBody(BaseModel):
    action: str
    params: dict = {}
    level: str | None = None


async def _run_action(rec: dict, approval_id: str | None, tool: str | None,
                      action: str, params: dict, ctx: dict) -> None:
    manager = _manager()
    try:
        if approval_id:
            await manager.wait_for_approval(approval_id)
        if tool:
            executor = ToolExecutor(manager, ctx)
            result_text = await executor.execute(
                {"name": tool, "args": params}, manager, ctx,
                already_authorized=True)
            try:
                rec["result"] = json.loads(result_text)
            except (json.JSONDecodeError, TypeError):
                rec["result"] = result_text
        elif action == "find_elements":
            rec["result"] = await accessibility.find_elements(params, limit=int(params.get("limit") or 50))
        elif action == "get_text":
            rec["result"] = await accessibility.get_text(params.get("path") or params.get("ref"))
        elif action == "focus_window":
            rec["result"] = await WindowManager().activate(params.get("id") or params.get("name"))
        else:
            raise ValueError(f"unsupported action: {action}")
        rec["status"] = "done"
    except PermissionDenied as exc:
        rec["status"] = "denied"
        rec["error"] = str(exc)
    except asyncio.CancelledError:
        rec["status"] = "cancelled"
        rec["error"] = "cancelled"
        raise
    except Exception as exc:  # noqa: BLE001
        rec["status"] = "error"
        rec["error"] = str(exc)


@router.post("/action")
async def computer_action(request: Request, body: ActionBody) -> dict:
    action = body.action
    if action not in ACTION_TO_TOOL:
        raise HTTPException(status_code=400, detail=f"unknown action: {action}")
    tool = ACTION_TO_TOOL[action]
    params = dict(body.params or {})
    ctx: dict[str, Any] = {}
    try:
        servers = (await request.app.state.repo.get_settings()).get("mcp_servers")
        if servers:
            ctx["mcp_servers"] = servers
    except Exception:
        pass
    settings = getattr(request.app.state, "settings", None)
    if settings is not None:
        ctx["settings"] = settings

    level_name = body.level or (tool_level_for(tool, params, ctx) if tool else "low")
    level = PermissionLevel.coerce(level_name)
    manager = _manager()

    action_id = uuid.uuid4().hex
    rec: dict[str, Any] = {
        "action_id": action_id, "approval_id": None, "status": "running",
        "action": action, "tool": tool, "level": level.value,
        "params": params, "result": None, "error": None,
    }
    approval_id = None
    if manager.needs_approval(level):
        approval_id, _fut = manager.create_pending(
            level, f"{action}", detail=json.dumps(params)[:500])
        rec["approval_id"] = approval_id
        rec["status"] = "pending"
        _by_approval[approval_id] = action_id
    _actions[action_id] = rec
    rec["task"] = asyncio.create_task(
        _run_action(rec, approval_id, tool, action, params, ctx))
    return _record_view(rec)


@router.get("/approvals/{approval_id}")
async def get_approval(approval_id: str) -> dict:
    action_id = _by_approval.get(approval_id) or approval_id
    rec = _actions.get(action_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="approval/action not found")
    return _record_view(rec)


@router.post("/approvals/{approval_id}/approve")
async def approve(approval_id: str) -> dict:
    if not _manager().approve(approval_id):
        raise HTTPException(status_code=404, detail="no such pending approval")
    action_id = _by_approval.get(approval_id, approval_id)
    return _record_view(_actions.get(action_id, {"action_id": action_id, "approval_id": approval_id}))


@router.post("/approvals/{approval_id}/deny")
async def deny(approval_id: str) -> dict:
    if not _manager().deny(approval_id):
        raise HTTPException(status_code=404, detail="no such pending approval")
    action_id = _by_approval.get(approval_id, approval_id)
    return _record_view(_actions.get(action_id, {"action_id": action_id, "approval_id": approval_id}))


class EmergencyBody(BaseModel):
    stopped: bool


@router.post("/emergency-stop")
async def emergency_stop(body: EmergencyBody) -> dict:
    manager = _manager()
    if body.stopped:
        manager.emergency_stop()
    else:
        manager.reset()
    return {
        "emergency_stopped": manager.emergency_stopped,
        "session_medium_granted": manager.session_grant_medium,
        "pending": manager.pending_list(),
    }


class GrantBody(BaseModel):
    medium: bool


@router.post("/session-grant")
async def session_grant(body: GrantBody) -> dict:
    manager = _manager()
    manager.grant_medium(bool(body.medium))
    return {"session_medium_granted": manager.session_grant_medium}
