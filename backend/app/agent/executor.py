"""Tool executor: permission gate first, then dispatch (Phase 7).

execute(call, permission_manager, ctx) -> str
  call: {"name": ..., "args": {...}} (also tolerates OpenAI-style
        {"function": {"name":..., "arguments": "..."}} and objects with
        .name/.arguments).
  ctx keys: on_event (async/sync callable), mcp_servers (list of dicts),
        provider, model, settings/data_dir, screenshot_dir.
Levels come from planner.TOOL_LEVELS; ask_mcp uses its server config level.
With already_authorized=True the permission check is skipped (API layer
already awaited approval).
"""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import shutil
from pathlib import Path

from app.agent.planner import TOOL_LEVELS
from app.security.approvals import PermissionDenied, PermissionLevel, get_permission_manager


def normalize_call(call) -> tuple[str, dict]:
    """Return (tool_name, args_dict) from dict/object tool-call shapes."""
    name, args = "", {}
    if isinstance(call, dict):
        fn = call.get("function") if isinstance(call.get("function"), dict) else None
        if fn:
            name = fn.get("name", "")
            args = fn.get("arguments") or {}
        else:
            name = call.get("name") or call.get("tool") or ""
            args = call.get("args") or call.get("arguments") or call.get("input") or {}
    else:
        name = getattr(call, "name", "") or ""
        args = getattr(call, "arguments", None)
        if args is None:
            args = getattr(call, "args", None)
        if args is None:
            args = getattr(call, "input", None)
        if args is None:
            args = {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {"value": args}
    if not isinstance(args, dict):
        args = {"value": args}
    return str(name), args


def find_mcp_server(ctx: dict, ref: str) -> dict | None:
    servers = ctx.get("mcp_servers") or []
    if isinstance(servers, dict):
        servers = list(servers.values())
    for srv in servers:
        if not isinstance(srv, dict):
            continue
        if ref in (str(srv.get("id", "")), str(srv.get("name", ""))):
            return srv
    return None


def tool_level_for(name: str, args: dict, ctx: dict) -> str:
    if name == "ask_mcp":
        srv = find_mcp_server(ctx, str(args.get("server", "")))
        if srv is not None and srv.get("level"):
            return PermissionLevel.coerce(srv["level"]).value
        return "medium"
    return TOOL_LEVELS.get(name, "medium")


def _desktop_entry_matches(entry: Path, desktop_id: str, app_name: str) -> bool:
    stem = entry.stem.lower()
    if desktop_id and stem == desktop_id.removesuffix(".desktop").lower():
        return True
    if not app_name:
        return False
    try:
        text = entry.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    display_name = next(
        (line[5:].strip().lower() for line in text.splitlines()
         if line.startswith("Name=")),
        "",
    )
    return any(app_name in candidate for candidate in (stem, display_name))


class ToolExecutor:
    def __init__(self, permission_manager=None, ctx: dict | None = None) -> None:
        self.permission_manager = permission_manager or get_permission_manager()
        self.ctx = dict(ctx or {})

    async def _emit(self, ctx: dict, type_: str, payload: dict) -> None:
        on_event = ctx.get("on_event")
        if on_event is None:
            return
        try:
            result = on_event(type_, payload)
            if inspect.isawaitable(result):
                await result
        except Exception:
            pass

    async def execute(self, call, permission_manager=None, ctx: dict | None = None,
                      already_authorized: bool = False) -> str:
        ctx = {**self.ctx, **(ctx or {})}
        manager = permission_manager or self.permission_manager
        name, args = normalize_call(call)
        if not name:
            raise ValueError("tool call has no name")
        if name not in TOOL_LEVELS:
            raise ValueError(f"unknown tool: {name}")
        allowed_tools = ctx.get("allowed_tools")
        if allowed_tools is not None and name not in allowed_tools:
            raise ValueError(f"tool {name!r} is not available for this task")
        level_str = tool_level_for(name, args, ctx)
        level = PermissionLevel.coerce(level_str)
        await self._emit(ctx, "agent.action", {"tool": name, "args": args, "level": level_str})
        if not already_authorized:
            if manager.needs_approval(level):
                await self._emit(ctx, "agent.approval_required", {
                    "tool": name, "args": args, "level": level_str,
                    "description": f"{name} {json.dumps(args)[:200]}"})
            await manager.check(level, name, detail=json.dumps(args)[:500])
        result = await self._dispatch(name, args, ctx)
        text = result if isinstance(result, str) else json.dumps(result, default=str)
        await self._emit(ctx, "agent.action_completed",
                         {"tool": name, "result_preview": text[:1000]})
        return text

    # -- dispatch -------------------------------------------------------------
    async def _dispatch(self, name: str, args: dict, ctx: dict):
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            raise ValueError(f"unknown tool: {name}")
        return await handler(args, ctx)

    # -- tools ------------------------------------------------------------------
    async def _tool_list_windows(self, args, ctx):
        from app.computer.window_manager import WindowManager
        return await WindowManager().list_windows()

    async def _tool_open_application(self, args, ctx):
        desktop_id = args.get("desktop_id") or args.get("id") or ""
        app_name = (args.get("name") or "").lower()
        dirs = [Path("/usr/share/applications"), Path.home() / ".local/share/applications"]
        match = None
        for d in dirs:
            if not d.is_dir():
                continue
            for entry in sorted(d.glob("*.desktop")):
                if _desktop_entry_matches(entry, desktop_id, app_name):
                    match = entry
                    break
            if match:
                break
        if match is None:
            raise RuntimeError(
                f"no .desktop entry matching desktop_id={desktop_id!r} name={app_name!r} "
                f"in {[str(d) for d in dirs]}")
        launcher = shutil.which("gtk-launch")
        cmd = [launcher, match.stem] if launcher else ["xdg-open", str(match)]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.sleep(0.6)
        # Best-effort verification: look for a process matching the Exec binary.
        verified = f"launched via {cmd[0]} pid={proc.pid}"
        try:
            exec_name = ""
            for line in match.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("Exec="):
                    exec_name = line[5:].split()[0].strip() if line[5:].strip() else ""
                    break
            if exec_name:
                pgrep = await asyncio.create_subprocess_exec(
                    "pgrep", "-f", os.path.basename(exec_name),
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                out, _ = await asyncio.wait_for(pgrep.communicate(), timeout=5)
                pids = out.decode().split()
                verified += f"; process check pgrep({os.path.basename(exec_name)}): {pids or 'none seen yet'}"
        except Exception:
            pass
        return {"desktop_file": str(match), "command": cmd, "verification": verified}

    async def _first_element(self, args):
        from app.computer import accessibility
        elements = await accessibility.find_elements(
            {"name": args.get("name", ""), "role": args.get("role", "")}, limit=10)
        if not elements:
            raise RuntimeError(f"no UI element matching {args!r}")
        return elements[0]

    async def _tool_click_element(self, args, ctx):
        from app.computer import accessibility
        element = await self._first_element(args)
        result = await accessibility.click_element(element["path"])
        return {"element": element, "result": result}

    async def _tool_move_mouse(self, args, ctx):
        from app.computer.mouse import move_sync
        return await asyncio.to_thread(move_sync, int(args["x"]), int(args["y"]))

    async def _tool_click_mouse(self, args, ctx):
        from app.computer.mouse import click_sync
        return await asyncio.to_thread(
            click_sync, int(args["x"]), int(args["y"]), int(args.get("button", 1)))

    async def _tool_type_into(self, args, ctx):
        from app.computer import accessibility
        text = str(args.get("text", ""))
        elements = await accessibility.find_elements(
            {"name": args.get("name", ""), "role": args.get("role", "")}, limit=10)
        editable = next((e for e in elements if e.get("has_editable_text")), None)
        if editable is not None:
            result = await accessibility.set_text(editable["path"], text)
            verify = await accessibility.get_text(editable["path"])
            return {"via": "atspi_editable_text", "element": editable,
                    "result": result, "verification_text": verify.get("text", "")[:200]}
        # Fallback: X11 typing at the current focus.
        from app.computer.keyboard import type_sync
        result = await asyncio.to_thread(type_sync, text)
        return {"via": "x11_type", "result": result,
                "note": "no editable AT-SPI element matched; typed via XTest"}

    async def _tool_read_screen(self, args, ctx):
        from app.vision import capture as capture_mod
        from app.vision.image_context import describe
        from app.vision.ocr import ocr_image
        settings = ctx.get("settings")
        dest = ctx.get("screenshot_dir") or (
            (settings.data_dir / "screenshots") if settings is not None else None)
        shot = await capture_mod.capture_screen(
            Path(dest) if dest else None)
        question = args.get("question") or "Describe what is on this screen."
        question += (
            f"\nThe original screenshot is {shot.width}x{shot.height} pixels. "
            "If you provide coordinates for desktop interaction, use this "
            "original pixel resolution, even if the image shown to you is resized."
        )
        provider = ctx.get("provider")
        if provider is not None:
            try:
                answer = await describe(question, shot.path, provider_name=(
                    getattr(provider, "name", "") or ""), model=ctx.get("model", ""),
                    provider=provider)
                return {"via": "vision", "backend": shot.backend,
                        "image": shot.path.name, "width": shot.width,
                        "height": shot.height, "answer": answer}
            except Exception as exc:  # noqa: BLE001 - fall back to OCR
                ctx.setdefault("_vision_error", str(exc))
        ocr = await asyncio.to_thread(ocr_image, shot.path)
        return {"via": "ocr", "backend": shot.backend, "image": shot.path.name,
                "width": shot.width, "height": shot.height,
                "ocr_engine": ocr["engine"],
                "vision_error": ctx.get("_vision_error"),
                "text": ocr["text"][:8000],
                "note": "no vision answer available; OCR text returned"}

    async def _tool_list_files(self, args, ctx):
        from app.tools import filesystem
        return filesystem.list_dir(args.get("path") or ".")

    async def _tool_read_file(self, args, ctx):
        from app.tools import filesystem
        return filesystem.read_file(args.get("path", ""), int(args.get("max_chars") or 20000))

    async def _tool_write_file(self, args, ctx):
        from app.tools import filesystem
        result = filesystem.write_file(args.get("path", ""), args.get("content", ""))
        result["verification"] = f"exists={Path(result['path']).exists()}"
        return result

    async def _tool_delete_path(self, args, ctx):
        from app.tools import filesystem
        return filesystem.delete_path(args.get("path", ""))

    async def _tool_open_url(self, args, ctx):
        from app.tools.browser import open_url
        return await open_url(args.get("url", ""))

    async def _tool_run_terminal(self, args, ctx):
        from app.tools.terminal import run_command
        return await run_command(args.get("argv"), timeout=float(args.get("timeout") or 30),
                                 cwd=args.get("cwd"))

    async def _tool_ask_mcp(self, args, ctx):
        from app.tools.mcp_client import MCPStdioClient
        ref = str(args.get("server", ""))
        srv = find_mcp_server(ctx, ref)
        if srv is None:
            raise RuntimeError(f"MCP server not configured: {ref!r}")
        if srv.get("enabled") is False:
            raise RuntimeError(f"MCP server disabled: {ref!r}")
        client = MCPStdioClient(
            str(srv.get("command", "")), list(srv.get("args") or []),
            dict(srv.get("env") or {}), srv.get("cwd"))
        try:
            await client.start()
            result = await client.call_tool(str(args.get("tool", "")), dict(args.get("args") or {}))
            return {"server": ref, "tool": args.get("tool"), **result}
        finally:
            await client.close()
