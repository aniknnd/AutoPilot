"""OpenAI-compatible provider client.

Used directly for arbitrary OpenAI-compatible endpoints (``CustomProvider``)
and subclassed for OpenAI / Groq. Wire format: ``POST {base}/chat/completions``
with SSE streaming, ``GET {base}/models``.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.providers.base import (
    ConnectionResult, LLMProvider, ModelInfo, ProviderCapabilities, ProviderError,
    ToolCall, content_parts, message_tool_calls, normalize_tool,
)

# Model-id prefixes whose vision / tool-calling support is documented by the
# vendor. Anything else is reported honestly as unsupported (False) rather
# than guessed — list_models must never over-claim capabilities.
_VISION_PREFIXES = (
    "gpt-4o", "gpt-4.1", "gpt-5", "chatgpt-4o", "o1", "o3", "o4",
    "vision", "llama-3.2-1", "llama-3.2-90v", "llama-3.2-11v",
    "pixtral", "mistral-small-3.1", "mistral-medium-3", "meta-llama/llama-4",
    "llama-4",
)
_TOOL_PREFIXES = (
    "gpt-4", "gpt-3.5-turbo", "gpt-5", "o1", "o3", "o4",
    "llama-3.1", "llama-3.3", "llama-4", "mixtral", "mistral",
    "qwen", "deepseek", "gemma",
)


def _prefix_match(model_id: str, prefixes: tuple[str, ...]) -> bool:
    mid = model_id.lower()
    # Strip a vendor namespace ("openai/gpt-4o") for matching.
    leaf = mid.split("/")[-1]
    return any(leaf.startswith(p) or mid.startswith(p) for p in prefixes)


class OpenAICompatibleProvider(LLMProvider):
    """Speaks the OpenAI Chat Completions API against any compatible base."""

    name = "custom"
    base_url = ""
    requires_api_key = False

    def __init__(self, base_url: str = "", api_key: str = "",
                 default_model: str = "", timeout_s: float = 120.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(transport=transport)
        if base_url:
            self.base_url = base_url
        self.base_url = (self.base_url or "").rstrip("/")
        self.api_key = api_key or ""
        self.default_model = default_model
        self.timeout_s = timeout_s
        self.capabilities = ProviderCapabilities(
            streaming=True, vision=True, tool_calling=True)

    # -- hooks subclasses override -----------------------------------------

    def _model_capabilities(self, model_id: str) -> ProviderCapabilities:
        """Honest per-model capabilities for this endpoint family."""
        return ProviderCapabilities(
            streaming=True,
            vision=_prefix_match(model_id, _VISION_PREFIXES),
            tool_calling=_prefix_match(model_id, _TOOL_PREFIXES),
        )

    # -- plumbing -----------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _client(self, timeout_s: float | None = None) -> httpx.AsyncClient:  # type: ignore[override]
        return super()._client(self.base_url, timeout_s or self.timeout_s,
                               headers=self._headers())

    def _require(self, model: str) -> str:
        if not self.base_url:
            raise ProviderError(
                f"No base URL configured for provider '{self.name}'. "
                "Set one in Settings.")
        if self.requires_api_key and not self.api_key:
            raise ProviderError(
                f"No API key configured for provider '{self.name}'. "
                "Add one in Settings.")
        model = model or self.default_model
        if not model:
            raise ProviderError(
                f"No model selected for provider '{self.name}'. "
                "Pick one in Settings.")
        return model

    @staticmethod
    def _translate_messages(messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for msg in messages:
            role = msg.get("role", "user")
            translated: dict[str, Any] = {"role": role}
            if role == "tool":
                translated["content"] = _content_text(msg.get("content"))
                if msg.get("tool_call_id"):
                    translated["tool_call_id"] = msg["tool_call_id"]
                if msg.get("name"):
                    translated["name"] = msg["name"]
                out.append(translated)
                continue
            parts = content_parts(msg.get("content"))
            wire_parts: list[dict] = []
            for part in parts:
                ptype = part.get("type")
                if ptype == "image":
                    data = part.get("data") or ""
                    mime = part.get("mime") or part.get("mime_type") \
                        or part.get("media_type") or "image/png"
                    wire_parts.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{data}"},
                    })
                elif ptype in ("text", "input_text", None):
                    wire_parts.append({"type": "text",
                                       "text": str(part.get("text") or "")})
                elif ptype == "image_url":
                    wire_parts.append(part)
            if len(wire_parts) == 1 and wire_parts[0].get("type") == "text":
                translated["content"] = wire_parts[0]["text"]
            elif wire_parts:
                translated["content"] = wire_parts
            else:
                translated["content"] = ""
            tool_calls = message_tool_calls(msg)
            if tool_calls:
                translated["tool_calls"] = [
                    {"id": tc["id"] or f"call_{i}", "type": "function",
                     "function": {"name": tc["name"],
                                  "arguments": json.dumps(tc["arguments"])}}
                    for i, tc in enumerate(tool_calls)
                ]
            out.append(translated)
        return out

    @staticmethod
    def _translate_tools(tools: list[dict]) -> list[dict]:
        out: list[dict] = []
        for tool in tools or []:
            name, description, params = normalize_tool(tool)
            if not name:
                continue
            out.append({
                "type": "function",
                "function": {"name": name, "description": description,
                             "parameters": params},
            })
        return out

    @staticmethod
    def _http_error(prefix: str, exc: Exception) -> ProviderError:
        return ProviderError(f"{prefix}: {exc}")

    # -- interface ----------------------------------------------------------

    async def test_connection(self) -> ConnectionResult:
        if not self.base_url:
            return ConnectionResult(
                False, f"No base URL configured for provider '{self.name}'.")
        if self.requires_api_key and not self.api_key:
            return ConnectionResult(
                False, f"No API key configured for provider '{self.name}'. "
                       "Add one in Settings.")
        try:
            async with self._client(timeout_s=10.0) as c:
                r = await c.get("/models")
                r.raise_for_status()
            return ConnectionResult(
                True, f"Provider '{self.name}' reachable at {self.base_url}")
        except Exception as exc:
            return ConnectionResult(
                False, f"Could not reach provider '{self.name}' at "
                       f"{self.base_url}. ({exc})")

    async def list_models(self) -> list[ModelInfo]:
        if not self.base_url:
            raise ProviderError(
                f"No base URL configured for provider '{self.name}'.")
        try:
            async with self._client(timeout_s=15.0) as c:
                r = await c.get("/models")
                r.raise_for_status()
                data = r.json().get("data", [])
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(
                f"Model list failed for provider '{self.name}': {exc}") from exc
        models: list[ModelInfo] = []
        for m in data:
            mid = (m or {}).get("id", "")
            if mid:
                models.append(ModelInfo(
                    id=mid, name=mid,
                    capabilities=self._model_capabilities(mid)))
        return models

    async def chat(self, messages: list[dict], model: str = "",
                   stream: bool = True) -> AsyncIterator[str]:
        model = self._require(model)
        payload: dict[str, Any] = {
            "model": model,
            "messages": self._translate_messages(messages),
            "stream": stream,
        }
        try:
            async with self._client() as c:
                if stream:
                    async with c.stream("POST", "/chat/completions",
                                        json=payload) as resp:
                        resp.raise_for_status()
                        async for line in resp.aiter_lines():
                            text = _sse_delta_text(line)
                            if text is None:
                                continue  # [DONE] or non-data line
                            if text:
                                yield text
                else:
                    r = await c.post("/chat/completions", json=payload)
                    r.raise_for_status()
                    yield _completion_text(r.json())
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(
                f"Chat failed for provider '{self.name}': {exc}") from exc

    async def chat_with_tools(self, messages: list[dict], tools: list[dict],
                              model: str = "") -> tuple[str | None, list[ToolCall]]:
        model = self._require(model)
        payload: dict[str, Any] = {
            "model": model,
            "messages": self._translate_messages(messages),
            "stream": False,
        }
        wire_tools = self._translate_tools(tools)
        if wire_tools:
            payload["tools"] = wire_tools
            payload["tool_choice"] = "auto"
        try:
            async with self._client() as c:
                r = await c.post("/chat/completions", json=payload)
                r.raise_for_status()
                data = r.json()
        except Exception as exc:
            raise ProviderError(
                f"Tool chat failed for provider '{self.name}': {exc}") from exc
        choices = data.get("choices") or []
        if not choices:
            return None, []
        message = choices[0].get("message") or {}
        text = message.get("content") or None
        calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            fn = raw.get("function") or {}
            calls.append(ToolCall(
                id=str(raw.get("id") or ""),
                name=str(fn.get("name") or raw.get("name") or ""),
                arguments=_parse_args(fn.get("arguments", raw.get("arguments"))),
            ))
        calls = [c for c in calls if c.name]
        return (text if text else None), calls


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    parts = content_parts(content)
    return "".join(str(p.get("text") or "") for p in parts
                   if p.get("type") in ("text", "input_text", None))


def _parse_args(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except ValueError:
            return {}
    return {}


def _completion_text(data: dict) -> str:
    choices = data.get("choices") or []
    if not choices:
        return ""
    content = (choices[0].get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(p.get("text") or "") for p in content
                       if isinstance(p, dict))
    return ""


def _sse_delta_text(line: str) -> str | None:
    """Text delta from one SSE line; None for [DONE]/blank/non-data lines."""
    if not line or not line.startswith("data:"):
        return None
    payload = line[len("data:"):].strip()
    if payload == "[DONE]":
        return None
    try:
        chunk = json.loads(payload)
    except ValueError:
        return None
    choices = chunk.get("choices") or []
    if not choices:
        return ""
    delta = choices[0].get("delta") or choices[0].get("message") or {}
    content = delta.get("content") or ""
    if isinstance(content, list):
        return "".join(str(p.get("text") or "") for p in content
                       if isinstance(p, dict))
    return content if isinstance(content, str) else ""


class CustomProvider(OpenAICompatibleProvider):
    """User-configured OpenAI-compatible endpoint (local/proxied/self-hosted)."""

    name = "custom"
    requires_api_key = False

    def _model_capabilities(self, model_id: str) -> ProviderCapabilities:
        # Unknown endpoints: claim streaming only — vision/tools depend on
        # whatever server sits behind the configured base_url.
        return ProviderCapabilities(streaming=True, vision=False,
                                    tool_calling=False)
