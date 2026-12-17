"""Provider-independent LLM interface (spec §6).

Messages exchanged with providers use an OpenAI-style dict shape::

    {"role": "system"|"user"|"assistant"|"tool",
     "content": str | list[parts],
     "tool_calls"?: [{"id": ..., "name": ..., "arguments": {...}}
                      | OpenAI wire shape],
     "tool_call_id"?: str, "name"?: str}

Content parts::

    {"type": "text", "text": "..."}
    {"type": "image", "data": <base64>, "mime": "image/png"}

Each adapter translates these into its own wire format.
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass
class ProviderCapabilities:
    streaming: bool = False
    vision: bool = False
    tool_calling: bool = False

    def to_dict(self) -> dict[str, bool]:
        return {
            "streaming": self.streaming,
            "vision": self.vision,
            "tool_calling": self.tool_calling,
        }


@dataclass
class ModelInfo:
    id: str
    name: str = ""
    capabilities: ProviderCapabilities = field(default_factory=ProviderCapabilities)


@dataclass
class ConnectionResult:
    ok: bool
    detail: str = ""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolResult:
    tool_call_id: str
    name: str
    content: str


# -- shared message/tool helpers -------------------------------------------


def parse_arguments(value: Any) -> dict[str, Any]:
    """Coerce a tool-call arguments value (dict or JSON string) to a dict."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError):
            return {}
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    return {}


def content_parts(content: Any) -> list[dict]:
    """Normalize message content to a list of part dicts (str -> one text part)."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    if isinstance(content, list):
        parts: list[dict] = []
        for part in content:
            if isinstance(part, str):
                parts.append({"type": "text", "text": part})
            elif isinstance(part, dict):
                parts.append(part)
        return parts
    if content is None:
        return []
    return [{"type": "text", "text": str(content)}]


def content_to_text(content: Any) -> str:
    """Join the text portions of message content (images ignored)."""
    return "".join(
        str(p.get("text") or "")
        for p in content_parts(content)
        if p.get("type") in ("text", "input_text", None)
    )


def content_images(content: Any) -> list[tuple[str, str]]:
    """Extract (base64_data, mime) pairs from image parts in content."""
    images: list[tuple[str, str]] = []
    for part in content_parts(content):
        mime = part.get("mime") or part.get("mime_type") or part.get("media_type") or ""
        if part.get("type") == "image" and part.get("data"):
            images.append((str(part["data"]), mime or "image/png"))
        elif part.get("type") == "inline_data":
            inline = part.get("inline_data") or part.get("inlineData") or {}
            if inline.get("data"):
                images.append((str(inline["data"]),
                               inline.get("mime_type") or inline.get("mimeType") or mime or "image/png"))
    return images


def normalize_tool_call(raw: Any) -> tuple[str, str, dict[str, Any]]:
    """Normalize a tool call in OpenAI wire shape or our {id,name,arguments} shape.

    Returns (id, name, arguments-dict).
    """
    if not isinstance(raw, dict):
        return "", "", {}
    fn = raw.get("function") if isinstance(raw.get("function"), dict) else {}
    call_id = str(raw.get("id") or fn.get("id") or "")
    name = str(raw.get("name") or fn.get("name") or "")
    args_raw = raw.get("arguments", fn.get("arguments", raw.get("input", {})))
    return call_id, name, parse_arguments(args_raw)


def normalize_tool(tool: Any) -> tuple[str, str, dict[str, Any]]:
    """Normalize a tool definition to (name, description, parameters-schema).

    Accepts OpenAI shape {"type":"function","function":{...}}, a plain
    {"name","description","parameters"|"input_schema"}, or our helpers.
    """
    if not isinstance(tool, dict):
        return "", "", {}
    fn = tool.get("function") if isinstance(tool.get("function"), dict) else tool
    name = str(fn.get("name") or tool.get("name") or "")
    description = str(fn.get("description") or tool.get("description") or "")
    params = fn.get("parameters") or fn.get("input_schema") or tool.get("parameters") \
        or tool.get("input_schema") or {}
    if not isinstance(params, dict):
        params = {}
    if not params:
        params = {"type": "object", "properties": {}}
    return name, description, params


def message_tool_calls(message: dict) -> list[dict]:
    """Tool calls attached to an assistant message, normalized to
    [{"id":..., "name":..., "arguments": {...}, "type": "function"}, ...]."""
    out: list[dict] = []
    for raw in message.get("tool_calls") or []:
        cid, name, args = normalize_tool_call(raw)
        if name:
            out.append({"id": cid, "type": "function", "name": name,
                        "arguments": args,
                        "function": {"name": name, "arguments": args}})
    return out


class ProviderError(RuntimeError):
    pass


class LLMProvider(ABC):
    """Common interface every provider adapter implements."""

    name: str = "base"
    capabilities: ProviderCapabilities = ProviderCapabilities()

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        # Optional httpx transport override — used by tests (MockTransport).
        self.transport = transport

    def _client(self, base_url: str, timeout_s: float,
                headers: dict[str, str] | None = None) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {"base_url": base_url, "timeout": timeout_s}
        if headers:
            kwargs["headers"] = headers
        transport = getattr(self, "transport", None)
        if transport is not None:
            kwargs["transport"] = transport
        return httpx.AsyncClient(**kwargs)

    @abstractmethod
    async def chat(self, messages: list[dict], model: str = "",
                   stream: bool = True) -> AsyncIterator[str]:
        """Yield response text chunks. Raises ProviderError on failure."""
        raise NotImplementedError
        yield  # pragma: no cover - makes this an async generator for type checkers

    async def chat_with_tools(self, messages: list[dict], tools: list[dict],
                              model: str = "") -> tuple[str | None, list[ToolCall]]:
        """One (non-streaming) round trip that may produce tool calls.

        Returns (text-or-None, tool-calls). Providers that cannot do tool
        calling raise ProviderError.
        """
        raise ProviderError(
            f"tool calling not supported by this provider ({self.name})")

    @abstractmethod
    async def list_models(self) -> list[ModelInfo]:
        raise NotImplementedError

    @abstractmethod
    async def test_connection(self) -> ConnectionResult:
        raise NotImplementedError
