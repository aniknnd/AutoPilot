"""MCP stdio client against tests/fake_mcp_server.py (echo/add tools)."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from app.tools.mcp_client import MCPStdioClient

FAKE = Path(__file__).with_name("fake_mcp_server.py")


def test_mcp_client_against_fake_server():
    async def scenario():
        client = MCPStdioClient(sys.executable, [str(FAKE)])
        try:
            info = await client.start()
            assert info["serverInfo"]["name"] == "fake-mcp"
            assert client.server_info["name"] == "fake-mcp"
            tools = await client.list_tools()
            assert {t["name"] for t in tools} == {"echo", "add"}
            add_schema = next(t for t in tools if t["name"] == "add")
            assert "a" in add_schema["inputSchema"]["properties"]

            res = await client.call_tool("add", {"a": 2, "b": 3})
            assert res["isError"] is False
            assert res["content"][0]["text"] == "5"

            res = await client.call_tool("add", {"a": 1.5, "b": 2.25})
            assert res["content"][0]["text"] == "3.75"

            res = await client.call_tool("echo", {"text": "hello mcp"})
            assert res["content"][0]["text"] == "hello mcp"
            assert res["isError"] is False

            res = await client.call_tool("does-not-exist", {})
            assert res["isError"] is True

            assert await client.ping() is True
        finally:
            await client.close()
    asyncio.run(scenario())


def test_mcp_client_bad_command_raises_clear_error():
    async def scenario():
        client = MCPStdioClient("/nonexistent/mcp-server-binary-xyz")
        try:
            await client.start()
            raise AssertionError("expected MCPError")
        except Exception as exc:
            assert "not found" in str(exc) or "No such" in str(exc)
        finally:
            await client.close()
    asyncio.run(scenario())
