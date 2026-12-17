"""Minimal MCP stdio client (Phase 7): JSON-RPC 2.0, newline-delimited.

Protocol: initialize (protocolVersion 2024-11-05) -> notifications/initialized
-> tools/list, tools/call, ping. Request ids are a local counter; responses
are matched by id to pending futures. Server stderr is drained and logged.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

log = logging.getLogger("bhai-ai.mcp")

PROTOCOL_VERSION = "2024-11-05"


class MCPError(RuntimeError):
    pass


class MCPStdioClient:
    def __init__(self, command: str, args: list[str] | None = None,
                 env: dict | None = None, cwd: str | None = None) -> None:
        self.command = command
        self.args = list(args or [])
        self.env = dict(env or {})
        self.cwd = cwd
        self._proc: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task | None = None
        self._stderr_task: asyncio.Task | None = None
        self._next_id = 1
        self._pending: dict[int, asyncio.Future] = {}
        self._server_info: dict = {}
        self._closed = False

    @property
    def server_info(self) -> dict:
        return self._server_info

    async def start(self, timeout: float = 30) -> dict:
        if self._proc is not None:
            return self._server_info
        env = {**os.environ, **{str(k): str(v) for k, v in self.env.items()}}
        try:
            self._proc = await asyncio.create_subprocess_exec(
                self.command, *self.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.cwd, env=env)
        except FileNotFoundError as exc:
            raise MCPError(f"MCP server command not found: {self.command!r}") from exc
        self._reader_task = asyncio.create_task(self._read_loop())
        self._stderr_task = asyncio.create_task(self._stderr_loop())
        result = await self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "bhai-ai", "version": "0.1.0"},
        }, timeout=timeout)
        if isinstance(result, dict):
            self._server_info = result.get("serverInfo") or {}
        await self.notify("notifications/initialized", {})
        return result if isinstance(result, dict) else {}

    async def _read_loop(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").strip()
                if not text:
                    continue
                try:
                    msg = json.loads(text)
                except json.JSONDecodeError:
                    log.debug("mcp non-json line ignored: %s", text[:200])
                    continue
                rid = msg.get("id")
                if rid is not None and rid in self._pending:
                    fut = self._pending.pop(rid)
                    if fut.done():
                        continue
                    if "error" in msg and msg["error"] is not None:
                        fut.set_exception(MCPError(f"MCP error {rid}: {msg['error']}"))
                    else:
                        fut.set_result(msg.get("result"))
                # else: server notification/request without id — ignored.
        except Exception as exc:  # noqa: BLE001
            log.debug("mcp reader loop ended: %s", exc)
        finally:
            self._fail_all_pending(MCPError("MCP server process ended / stdout closed"))

    async def _stderr_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            while True:
                line = await proc.stderr.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").rstrip()
                if text:
                    log.debug("[mcp stderr] %s", text)
        except Exception:
            pass

    def _fail_all_pending(self, exc: Exception) -> None:
        pending = list(self._pending.values())
        self._pending.clear()
        for fut in pending:
            if not fut.done():
                fut.set_exception(exc)

    async def _write(self, payload: dict) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise MCPError("MCP client not started")
        if self._proc.returncode is not None:
            raise MCPError(f"MCP server exited early (rc={self._proc.returncode})")
        data = (json.dumps(payload) + "\n").encode()
        try:
            self._proc.stdin.write(data)
            await self._proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise MCPError(f"cannot write to MCP server: {exc}") from exc

    async def request(self, method: str, params: dict | None = None,
                      timeout: float = 30) -> Any:
        rid = self._next_id
        self._next_id += 1
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            await self._write({"jsonrpc": "2.0", "id": rid, "method": method,
                               "params": params or {}})
        except Exception:
            self._pending.pop(rid, None)
            raise
        try:
            return await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
        except asyncio.TimeoutError:
            self._pending.pop(rid, None)
            raise MCPError(f"MCP request '{method}' timed out after {timeout}s") from None

    async def notify(self, method: str, params: dict | None = None) -> None:
        await self._write({"jsonrpc": "2.0", "method": method, "params": params or {}})

    async def list_tools(self, timeout: float = 30) -> list[dict]:
        result = await self.request("tools/list", {}, timeout=timeout)
        tools = []
        for t in (result or {}).get("tools", []) if isinstance(result, dict) else []:
            tools.append({
                "name": t.get("name", ""),
                "description": t.get("description", ""),
                "inputSchema": t.get("inputSchema") or t.get("input_schema") or {},
            })
        return tools

    async def call_tool(self, name: str, args: dict | None = None,
                        timeout: float = 60) -> dict:
        result = await self.request(
            "tools/call", {"name": name, "arguments": args or {}}, timeout=timeout)
        if not isinstance(result, dict):
            return {"content": [{"type": "text", "text": str(result)}], "isError": False}
        return {
            "content": result.get("content", []),
            "isError": bool(result.get("isError", False)),
        }

    async def ping(self, timeout: float = 10) -> bool:
        try:
            await self.request("ping", {}, timeout=timeout)
            return True
        except Exception:
            return False

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        proc = self._proc
        if proc is not None:
            try:
                if proc.stdin is not None:
                    proc.stdin.write_eof()
            except Exception:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except Exception:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
        for task in (self._reader_task, self._stderr_task):
            if task is not None and not task.done():
                task.cancel()
        self._fail_all_pending(MCPError("MCP client closed"))
        self._proc = None
