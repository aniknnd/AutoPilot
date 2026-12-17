"""Tools catalog + MCP server config endpoints (Phase 7).

Router prefix /tools (mounted under /api by main.py):
  GET  /api/tools                      builtin catalog [{name, description, level}]
  GET  /api/tools/mcp/servers          configured MCP servers (settings key mcp_servers)
  PUT  /api/tools/mcp/servers          replace server configs
  POST /api/tools/mcp/{id}/test        spawn server, list its tools
  GET  /api/tools/mcp/{id}/tools       list tools of a configured server
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.agent.planner import TOOL_CATALOG
from app.tools.mcp_client import MCPStdioClient

router = APIRouter(prefix="/tools", tags=["tools"])


async def _servers(request: Request) -> list[dict]:
    try:
        cfg = await request.app.state.repo.get_settings()
    except Exception:
        return []
    servers = cfg.get("mcp_servers") or []
    return [s for s in servers if isinstance(s, dict)] if isinstance(servers, list) else []


def _find(servers: list[dict], ref: str) -> dict | None:
    for srv in servers:
        if ref in (str(srv.get("id", "")), str(srv.get("name", ""))):
            return srv
    return None


@router.get("")
async def tools_catalog() -> list[dict]:
    return TOOL_CATALOG


@router.get("/mcp/servers")
async def list_mcp_servers(request: Request) -> list[dict]:
    return await _servers(request)


class ServersBody(BaseModel):
    servers: list[dict]


@router.put("/mcp/servers")
async def put_mcp_servers(request: Request, body: ServersBody) -> dict:
    cleaned = []
    for srv in body.servers:
        if not isinstance(srv, dict):
            continue
        cleaned.append({
            "id": str(srv.get("id") or srv.get("name") or "server"),
            "name": str(srv.get("name") or srv.get("id") or "server"),
            "command": str(srv.get("command") or ""),
            "args": [str(a) for a in (srv.get("args") or [])],
            "env": {str(k): str(v) for k, v in dict(srv.get("env") or {}).items()},
            "cwd": srv.get("cwd"),
            "enabled": bool(srv.get("enabled", True)),
            "level": str(srv.get("level") or "medium").lower(),
        })
    await request.app.state.repo.set_settings({"mcp_servers": cleaned})
    return {"servers": cleaned}


async def _spawn_and_list(srv: dict) -> list[dict]:
    client = MCPStdioClient(str(srv.get("command", "")), list(srv.get("args") or []),
                            dict(srv.get("env") or {}), srv.get("cwd"))
    try:
        await client.start()
        return await client.list_tools()
    finally:
        await client.close()


@router.post("/mcp/{server_id}/test")
async def test_mcp_server(request: Request, server_id: str) -> dict:
    srv = _find(await _servers(request), server_id)
    if srv is None:
        raise HTTPException(status_code=404, detail=f"MCP server not found: {server_id}")
    try:
        tools = await _spawn_and_list(srv)
        return {"ok": True, "server": server_id, "tools": tools, "error": None}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "server": server_id, "tools": [], "error": str(exc)}


@router.get("/mcp/{server_id}/tools")
async def mcp_server_tools(request: Request, server_id: str) -> dict:
    srv = _find(await _servers(request), server_id)
    if srv is None:
        raise HTTPException(status_code=404, detail=f"MCP server not found: {server_id}")
    try:
        tools = await _spawn_and_list(srv)
        return {"server": server_id, "tools": tools}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
