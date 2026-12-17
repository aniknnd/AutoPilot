#!/usr/bin/env python3
"""Fake MCP stdio server for tests (stdlib only).

Speaks newline-delimited JSON-RPC on stdio:
  initialize -> result{protocolVersion, capabilities, serverInfo}
  tools/list -> echo{text}, add{a,b}
  tools/call -> echo / add (errors as isError content)
  ping -> {}
Notifications (no id) are ignored. Unknown methods -> -32601.
"""
import json
import sys


def send(payload):
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


TOOLS = [
    {"name": "echo", "description": "Echo back the given text",
     "inputSchema": {"type": "object",
                     "properties": {"text": {"type": "string"}},
                     "required": ["text"]}},
    {"name": "add", "description": "Add two numbers",
     "inputSchema": {"type": "object",
                     "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
                     "required": ["a", "b"]}},
]


def fmt_num(value):
    return str(int(value)) if float(value).is_integer() else str(value)


def handle(msg):
    rid = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}
    if rid is None:
        return  # notification
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake-mcp", "version": "0.1.0"}}})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": rid, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        if name == "echo":
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": str(arguments.get("text", ""))}],
                "isError": False}})
        elif name == "add":
            try:
                total = float(arguments.get("a", 0)) + float(arguments.get("b", 0))
                text = fmt_num(total)
                is_error = False
            except (TypeError, ValueError) as exc:
                text, is_error = f"bad arguments: {exc}", True
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": text}], "isError": is_error}})
        else:
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": f"unknown tool: {name}"}],
                "isError": True}})
    else:
        send({"jsonrpc": "2.0", "id": rid,
              "error": {"code": -32601, "message": f"method not found: {method}"}})


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        handle(msg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
